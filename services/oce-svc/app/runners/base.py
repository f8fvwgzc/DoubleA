"""What every runner gets: the run, its prompt and tools, an event emitter, and the live control channel (R55).

Control messages arrive on Redis pub/sub `oce:run:<id>:control` (any oce-svc instance can publish; the one that runs
the run listens). Types: stop | pause | resume | message {text, by} | approval {approval_id, decision, by}.

The harness timeout (`deadline`) counts only while the run's status is `running`: waiting for a person's approval
and paused time are not the agent's time, so `set_status` holds the clock for them.
"""

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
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


class Stopped(Exception):
    """The user stopped the run (or it timed out)."""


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

    @property
    def text(self) -> str:
        return "".join(self.output)

    async def set_status(self, status: str) -> None:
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
        self.stopped = asyncio.Event()
        self._task: asyncio.Task | None = None

    async def start(self) -> None:
        pubsub = redis().pubsub()
        await pubsub.subscribe(k("run", self.run_id, "control"))
        self._task = asyncio.create_task(self._listen(pubsub))

    async def close(self) -> None:
        if self._task:
            self._task.cancel()
        for f in self.approvals.values():
            if not f.done():
                f.set_result("cancel")

    async def _listen(self, pubsub) -> None:
        try:
            async for m in pubsub.listen():
                if m.get("type") != "message":
                    continue
                try:
                    self.dispatch(json.loads(m["data"]))
                except ValueError, KeyError:
                    log.warning("run %s: bad control message", self.run_id)
        finally:
            await pubsub.aclose()

    def dispatch(self, msg: dict) -> None:
        if msg.get("type") == "approval":
            f = self.approvals.get(str(msg.get("approval_id")))
            if f and not f.done():
                f.set_result(msg.get("decision") or "decline")
            return
        if msg.get("type") == "stop":
            self.stopped.set()
        self.queue.put_nowait(msg)

    def pending(self) -> list[dict]:
        out = []
        while not self.queue.empty():
            out.append(self.queue.get_nowait())
        return out

    async def wait_approval(self, approval_id: str, timeout_s: float) -> str:
        f = asyncio.get_running_loop().create_future()
        self.approvals[approval_id] = f
        try:
            return await asyncio.wait_for(f, timeout_s)
        except TimeoutError:
            return "decline"
        finally:
            self.approvals.pop(approval_id, None)


async def publish(run_id: uuid.UUID | str, msg: dict[str, Any]) -> int:
    """Send a control message to whichever instance runs it. Returns the number of listeners."""
    return await redis().publish(k("run", run_id, "control"), json.dumps(msg))
