"""What every runner gets: the run, its prompt and tools, an event emitter, and the live control channel (R55).

Control messages arrive on Redis pub/sub `oce:run:<id>:control` (any oce-svc instance can publish; the one that runs
the run listens, and subscribes again when the connection is lost). Types: stop | pause | resume | message {text, by} |
approval {approval_id, decision, by}. A stop is also stored, so one that was sent while nobody listened is found.

The harness timeout (`deadline`) counts only while the run's status is `running`: waiting for a person's approval
and paused time are not the agent's time, so `set_status` holds the clock for them.
"""

import asyncio
import contextlib
import json
import logging
import uuid
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from ..features.tools import ToolCtx, ToolSpec
from ..prompts.assemble import Assembled
from ..utils.events import Emitter
from ..utils.redact import Redactor
from ..utils.redis import k, redis

log = logging.getLogger("oce.runner")
HOLD_MAX_S = 3600.0  # a run that waits for a person (paused, or an approval) longer than this times out
LISTEN_AGAIN_S = 1.0  # after a lost connection to Redis
STOP_KEPT_S = 600


class Stopped(Exception):
    """The user stopped the run (or it timed out)."""


class Paused(Exception):
    """A pause closed the approval that a tool call waited for (`Control.pause`): nobody decided."""


@dataclass
class RunContext:
    run_id: uuid.UUID
    workspace_id: str
    kind: str
    agent: dict
    harness: dict
    prompt: Assembled
    tools: list[ToolSpec]
    tool_ctx: ToolCtx
    emit: Emitter
    redactor: Redactor
    control: Control
    session_key: str
    trigger: dict
    input: dict
    secrets: dict = field(default_factory=dict)  # github {token, repo, ...}, mcp_key: memory only
    route: Any = None  # utils/models.Route: the enabled model + effort + key for this workspace (R59)
    output: list[str] = field(default_factory=list)
    result: dict = field(default_factory=dict)
    thread_id: str | None = None
    on_status: Callable[[str], Awaitable[None]] | None = None
    approved_tools: set[str] = field(default_factory=set)  # "acceptForSession" in this run (approval.py)
    created_at: datetime | None = None  # when the run was made: orders it among its conversation's runs
    # the harness timeout (execute.py): held while a person is waited for
    deadline: asyncio.Timeout | None = None
    held: float | None = field(default=None, repr=False)  # seconds left on the held deadline
    space: Any = None  # the control namespace of the run (R91), models.Space
    _changing: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)

    @property
    def text(self) -> str:
        return "".join(self.output)

    async def set_status(self, status: str) -> None:
        """One change at a time. While an approval is open the run is not `running`: a person must still decide."""
        async with self._changing:
            if status == "running" and self.control.approvals:
                status = "waiting"
            self.clock(status)
            if self.on_status:
                await self.on_status(status)

    def clock(self, status: str) -> None:
        """Hold the harness timeout while the run is `waiting` or `paused` (at most HOLD_MAX_S, so a forgotten
        pause does not keep its agent busy for good); `running` gives the rest of it back."""
        t = self.deadline
        if t is None or t.expired():
            return
        now = asyncio.get_running_loop().time()
        try:
            if status == "running":
                if self.held is not None:
                    t.reschedule(now + self.held)
                    self.held = None
            elif self.held is None and t.when() is not None:
                self.held = max(t.when() - now, 0.0)
                t.reschedule(now + HOLD_MAX_S)
        except RuntimeError:  # the timeout block already ended
            self.held = None


class Control:
    """Queue of user commands for one run + futures for pending approvals."""

    def __init__(self, run_id: uuid.UUID):
        self.run_id = run_id
        self.queue: asyncio.Queue[dict] = asyncio.Queue()
        self.approvals: dict[str, asyncio.Future] = {}
        self.watching = False  # a tool call is watched (`watch`): a pause closes its approval at once
        self.pausing = False  # nobody is asked now (`pause`)
        self.stopped = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        self._task = asyncio.create_task(self._listen(await self._subscribe()))

    async def _subscribe(self):
        pubsub = redis().pubsub()
        try:
            await pubsub.subscribe(k("run", self.run_id, "control"))
            await pubsub.get_message(timeout=5)  # Redis has answered: from here on no message is missed
            if stop := await redis().get(k("run", self.run_id, "stop")):  # sent while nobody listened
                self.dispatch(json.loads(stop))
        except BaseException:
            await _close(pubsub)
            raise
        return pubsub

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
        for f in self.approvals.values():
            if not f.done():
                f.set_result("cancel")

    async def _listen(self, pubsub) -> None:
        """Until `close`, also through a lost connection: else nobody could stop or approve the run any more."""
        try:
            while True:
                try:
                    if pubsub is None:
                        pubsub = await self._subscribe()
                    m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15)
                except Exception as e:  # noqa: BLE001  (Redis is away: connect again)
                    log.warning("run %s: control channel: %s", self.run_id, type(e).__name__)
                    await _close(pubsub)
                    pubsub = None
                    await asyncio.sleep(LISTEN_AGAIN_S)
                    continue
                if m is None:
                    continue
                try:
                    self.dispatch(json.loads(m["data"]))
                except ValueError, KeyError:
                    log.warning("run %s: bad control message", self.run_id)
        finally:
            await _close(pubsub)

    def dispatch(self, msg: dict) -> None:
        if msg.get("type") == "approval":
            f = self.approvals.get(str(msg.get("approval_id")))
            if f and not f.done():
                f.set_result(msg.get("decision") or "decline")
            if not msg.get("ends"):
                return
            msg = {"type": "stop", "by": msg.get("by")}
        if msg.get("type") == "stop":
            self.stopped.set()
        elif msg.get("type") == "pause" and self.watching:  # now: an accept right behind it comes too late
            self.pause()
        self.queue.put_nowait(msg)

    async def unless_stopped(self, work: Coroutine) -> Any:
        """Wait for the work, but not longer than until somebody stops the run."""
        job, stop = asyncio.create_task(work), asyncio.create_task(self.stopped.wait())
        try:
            await asyncio.wait({job, stop}, return_when=asyncio.FIRST_COMPLETED)
            if not job.done():
                raise Stopped("stopped by user")
            return job.result()
        finally:
            for t in (job, stop):
                t.cancel()
            await asyncio.gather(job, stop, return_exceptions=True)

    async def watch(self, job: asyncio.Task, on_message: Callable[[dict], Awaitable[None]]) -> dict | None:
        """Until the tool call ended, or a stop or pause came: that one is given back, it counts after the call. A
        pause also ends the call's wait for a person. Whoever calls this takes `watching` back when the call ended.
        """
        self.watching = True
        while not job.done():
            ctl = asyncio.create_task(self.queue.get())
            try:
                await asyncio.wait({job, ctl}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                ctl.cancel()  # a message that it has not taken stays in the queue
            if not ctl.done():
                continue
            msg = ctl.result()
            if msg.get("type") == "pause":
                self.pause()
            if msg.get("type") in ("stop", "pause"):
                return msg
            await on_message(msg)
        return None

    def pause(self) -> None:
        """Close the open approvals, and let none open until `pausing` is taken back."""
        self.pausing = True
        for f in self.approvals.values():
            if not f.done():
                f.set_result("paused")

    def pending(self) -> list[dict]:
        out = []
        while not self.queue.empty():
            out.append(self.queue.get_nowait())
        return out

    async def wait_approval(self, approval_id: str, timeout_s: float) -> str:
        f = asyncio.get_running_loop().create_future()
        self.approvals[approval_id] = f
        if self.pausing:  # it came while the approval was stored
            f.set_result("paused")
        try:
            return await asyncio.wait_for(f, timeout_s)
        except TimeoutError:
            return "decline"
        finally:
            self.approvals.pop(approval_id, None)


async def _close(pubsub) -> None:
    if pubsub is not None:
        with contextlib.suppress(Exception):
            await pubsub.aclose()


async def publish(run_id: uuid.UUID | str, msg: dict[str, Any]) -> int:
    """Send a control message to whichever instance runs it. Returns the number of listeners. A stop also counts as
    heard while the run has its lease: its listener is connecting again and finds the stop then."""
    r, text, stop = redis(), json.dumps(msg), msg.get("type") == "stop"
    if stop:
        await r.set(k("run", run_id, "stop"), text, ex=STOP_KEPT_S)
    heard = await r.publish(k("run", run_id, "control"), text)
    return heard or (int(await r.exists(k("lease", run_id))) if stop else 0)
