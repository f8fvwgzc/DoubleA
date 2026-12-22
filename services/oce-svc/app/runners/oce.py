"""OpenClaw Enterprise runner: chat, propose and plan runs on the agent's own OCE Agent (R88, R90, docs/oce.md).

A run talks to its DoubleA agent's OCE Agent (`ctx.route.agent_id`, picked by utils/models.route) through OCC
`POST /agents/{id}/chat` (utils/occ.py): native Chat Completions SSE.
- Request: the system message (prompt layers 1–6), then layer 7 as the user message. DoubleA tools go as client
  function tools (`ToolSpec.chat()`; WIRE renames the ones that clash with OpenClaw's own). No model field and no
  x-openclaw-* headers: OCC fixes the model and effort per Agent.
- One OCC session per conversation, person and Agent revision: the `user` label is a hash of the session key and
  the revision (every deploy is a new revision, and OCC does not promise a session across revisions). Redis
  `oce:occ:seen:<agent_id>:<label>` holds a mark: when the last run that this session holds was made. No mark →
  the conversation's last runs go first as text (history bootstrap). A mark → only the runs made after it (they
  ran on another revision). Only runs the same person started count. The mark moves when OCC sent at least one
  event for the run's request (also when the answer was then cut), and never back. One run at a time sends the
  first request of a session (Redis lock `oce:occ:seenlock:<agent_id>:<label>`), so two runs of one conversation
  that start together do not both send the history. OCE_CHAT_HISTORY=replay sends no label and the whole
  transcript every request instead.
- finish_reason `tool_calls`: every call runs here (`run_tool`: the approval gate, then the tool bridge and Cedar
  in work-svc); the next request carries the assistant tool calls and the role:tool results, system and tools
  re-sent (they apply per request). Past the harness's `max_tool_calls` the model gets one more answer; if that
  one asks for tools again the run ends with an error. A call the person declined counts as a call too.
- Live control (R55): stop and pause cancel the open request (the tools are ours, so nothing runs half-way) and
  hold the tool calls that have not started; a pause closes an open approval (its call is gated again later). Resume
  sends the queued messages or "Continue where you stopped."; a message mid-answer waits for the next turn.
"""

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from ..config import settings
from ..db import Session
from ..features import tools as tool_bridge
from ..models import Run
from ..utils import occ, occ_locks
from ..utils.openai_text import BILLING, CREDITS, KEY, RATE, RATE_LIMITED, WRONG_KEY
from ..utils.redis import k, redis
from . import approval
from .base import Paused, RunContext, Stopped
lazy from ..utils import occ_agents

log = logging.getLogger("oce.runner.oce")
NotConnected = occ.NotConnected  # execute.py logs it in one line, no traceback
WIRE = {
    "web_search": "doublea_web_search",
    "notify": "doublea_notify",
}  # DoubleA tools named like an OpenClaw tool (400 on a clash)
LOCAL = {v: key for key, v in WIRE.items()}
CONTINUE = "Continue where you stopped."
GAP = "\n\n"  # between two answers of one run (before and after a tool round, or two queued messages)
HISTORY_RUNS = 20  # earlier runs of a conversation a new session gets
HISTORY_CHARS = 20_000  # per message
SEEN_TTL_S = 30 * 24 * 3600
FIRST_WAIT_S = 20.0  # how long a run waits for another run's first request to the same session
FIRST_TTL_S = 60.0  # that lock's life without its holder (utils/occ_locks.lock renews it while held)

# CREDITS, WRONG_KEY and RATE_LIMITED come from utils/openai_text.py: the prompt improver says the same.
PAUSED = (
    "OpenClaw paused this workspace's OpenAI key for about 10 minutes after OpenAI refused it (no credits or a "
    "wrong key): fix it at platform.openai.com, then try again after the pause"
)
CUT_OFF = "the reply was cut off (agent redeployed or OCC deadline): send it again"
BY_STATUS = {
    401: "OCC_API_KEY refused: run make oce-key, then restart oce-svc",
    403: "OCC_API_KEY may not use this agent (it needs operate on the Agent): run make oce-key, then restart "
    "oce-svc",
    404: "the agent is gone (it is being recreated): try again in a minute",
    408: "the request was too large or too slow to send to the agent: shorten it or start a new chat",
    413: "the request was too large or too slow to send to the agent: shorten it or start a new chat",
    501: "this OpenClaw Enterprise compute driver cannot chat over HTTP",
    502: CUT_OFF,
    503: "the agent is stopped or still deploying: try again in a minute",
    504: "the agent did not answer in time: send it again",
}
_PAUSE = "temporarily disabled after a provider auth/billing failure"
_401 = re.compile(r"(?<!\d)401(?!\d)")  # the number alone, not inside a token count or a request id


def _unauthorized(text: str) -> bool:
    """An agent error that reports an HTTP 401 from the model provider."""
    return bool(_401.search(text)) and any(w in text for w in ("unauthorized", "status", "http"))


def explain(err: Exception) -> str:
    """A failed OCC call in words a person can act on. Never holds a key (utils/occ.py redacts OCC's text)."""
    if isinstance(err, occ.NotConnected) or not isinstance(err, occ.OccError):
        return str(err) or type(err).__name__
    text = f"{err.code} {err.message}".lower()
    if _PAUSE in text:
        return PAUSED
    if any(w in text for w in BILLING):
        return CREDITS
    if any(w in text for w in KEY) or (err.code == "AGENT_ERROR" and _unauthorized(text)):
        return WRONG_KEY
    if err.status == 429 or any(w in text for w in RATE):
        return RATE_LIMITED
    if err.code in ("STREAM_CUT", "CONNECTION_LOST"):
        return CUT_OFF
    if err.code == "BAD_RESPONSE":
        return err.message
    if err.status in BY_STATUS:
        return BY_STATUS[err.status]
    if err.code == "AGENT_ERROR":
        return f"the agent failed: {err.message}"
    return f"{err}" + (f" (OCC request {err.request_id})" if err.request_id else "")


def label(session_key: str, revision: str | None = None) -> str:
    """The OCC conversation label of a session on one Agent revision: 64 bytes (OCC takes 1–128 and hashes it
    with caller and Agent). A new revision gives a new label, so a redeployed Agent starts a clean session."""
    text = f"{session_key}|rev:{revision}" if revision else session_key
    return "dw1-" + hashlib.sha256(text.encode()).hexdigest()[:60]


def wire_name(name: str) -> str:
    return WIRE.get(name, name)


def local_name(name: str) -> str:
    return LOCAL.get(name, name)


def chat_tools(specs: list[tool_bridge.ToolSpec]) -> list[dict]:
    """The run's tools in the chat shape, under their wire names."""
    out = []
    for t in specs:
        d = t.chat()
        d["function"]["name"] = wire_name(t.name)
        out.append(d)
    return out


def user(text: str) -> dict:
    return {"role": "user", "content": text}


def tool_message(out: dict) -> dict:
    """`run_tool`'s output as the chat role:tool message."""
    return {"role": "tool", "tool_call_id": out["call_id"], "content": out["output"]}


def _choices(event: dict) -> list[dict]:
    got = event.get("choices")
    return [c for c in got if isinstance(c, dict)] if isinstance(got, list) else []


@dataclass
class Reply:
    """One streamed answer: its text, its tool calls by index (arguments come in slices), the finish reason."""

    text: list[str] = field(default_factory=list)
    calls: dict[int, dict] = field(default_factory=dict)
    finish: str | None = None

    def add_call(self, tc: dict) -> None:
        idx = tc.get("index") if isinstance(tc.get("index"), int) else 0
        slot = self.calls.setdefault(idx, {"id": "", "name": "", "arguments": []})
        if tc.get("id"):
            slot["id"] = str(tc["id"])
        fn = tc.get("function") if isinstance(tc.get("function"), dict) else {}
        if fn.get("name") and not slot["name"]:
            slot["name"] = str(fn["name"])
        if isinstance(fn.get("arguments"), str):
            slot["arguments"].append(fn["arguments"])


async def _cancel(task: asyncio.Task) -> None:
    """Cancel a request and wait until its connection is closed. Its own error no longer matters."""
    task.cancel()
    await asyncio.wait({task})
    if not task.cancelled():
        task.exception()


def _mark(raw: Any) -> datetime | None:
    """A session's stored mark as a time (None: no mark, or one from before marks were times)."""
    try:
        return datetime.fromisoformat(raw.decode() if isinstance(raw, bytes) else str(raw)) if raw else None
    except ValueError:
        return None


def _newer(when: datetime, mark: datetime | None) -> bool:
    """`when` is after the stored mark (or there is none, or the two cannot be compared)."""
    try:
        return mark is None or when > mark
    except TypeError:  # one has a time zone and the other has not
        return True


async def earlier_turns(workspace_id: str, conversation: str, run_id: uuid.UUID, by: str | None = None,
                        after: datetime | None = None) -> list[dict]:  # fmt: skip
    """The last HISTORY_RUNS succeeded runs of a conversation that the same person (`by`) started, oldest first:
    input message → user, output → assistant. `after`: only runs made after that time. The conversation string
    alone is not trusted: another member could send it, so the starter must match too."""
    started_by = Run.trigger["by"].as_string()
    where = [Run.workspace_id == uuid.UUID(str(workspace_id)), Run.status == "succeeded",
             Run.trigger["conversation"].as_string() == conversation, Run.id != run_id,
             started_by == str(by) if by else started_by.is_(None)]  # fmt: skip
    if after is not None:
        where.append(Run.created_at > after)
    async with Session() as db:
        q = select(Run.input, Run.output).where(*where).order_by(Run.created_at.desc()).limit(HISTORY_RUNS)
        rows = (await db.execute(q)).all()
    out: list[dict] = []
    for inp, output in reversed(rows):
        if said := str((inp or {}).get("message") or "").strip():
            out.append(user(said[:HISTORY_CHARS]))
        if (output or "").strip():
            out.append({"role": "assistant", "content": output[:HISTORY_CHARS]})
    return out


class OceRun:
    def __init__(self, ctx: RunContext):
        self.ctx = ctx
        self.agent_id = ctx.route.agent_id
        self.replay = settings().oce_chat_history == "replay"
        self.label = None if self.replay else label(ctx.session_key, getattr(ctx.route, "revision", None))
        self.system = {"role": "system", "content": ctx.prompt.system}
        self.tools = chat_tools(ctx.tools)
        self.transcript: list[dict] = []  # everything after the system message; replay sends all of it
        self.next: list[dict] | None = None  # the messages of the next request
        self.queued: list[str] = []
        self.paused = False
        self.seen: str | None = None  # the session's mark key, until OCC answered once in this run
        self.answered = False  # OCC sent at least one event in this run: its session holds what was sent
        self.first = contextlib.AsyncExitStack()  # the first-request lock of a session without a mark
        self.gap = False  # the next answer follows a tool round or a new message: GAP goes before its text
        self.in_round = False  # tool calls are running: a resume must not build the next request
        self.over = False  # past the tool call limit: one more answer, then the run ends

    def body(self, messages: list[dict]) -> dict:
        self.transcript += messages
        sent = self.transcript if self.replay else messages
        body: dict[str, Any] = {"stream": True, "messages": [self.system, *sent]}
        if self.label:
            body["user"] = self.label
        if self.tools:
            body["tools"], body["tool_choice"] = self.tools, "auto"
        return body

    async def history(self) -> list[dict]:
        """The earlier turns of the conversation that OCC's session does not hold: the last ones when this label
        is new to the Agent (or in replay mode), else the runs made after the session's mark (none, normally).
        [] for a run outside a conversation."""
        trigger = self.ctx.trigger or {}
        conv = trigger.get("conversation")
        if not conv:
            return []
        after = None
        if not self.replay:
            self.seen = k("occ", "seen", self.agent_id, self.label)
            after = _mark(await redis().get(self.seen))
            if after is None:
                after = await self.alone()
        return await earlier_turns(
            self.ctx.workspace_id, str(conv), self.ctx.run_id, trigger.get("by"), after
        )

    async def alone(self) -> datetime | None:
        """A session without a mark: wait until no other run is in its first request to it, then read the mark
        again (that run may have written it). The lock is held until this run's first request ends (`loop`).
        Still taken after FIRST_WAIT_S: go on without it (the history may then be sent twice)."""
        key = k("occ", "seenlock", self.agent_id, self.label)
        try:
            await self.first.enter_async_context(occ_locks.lock(key, FIRST_WAIT_S, FIRST_TTL_S))
        except occ_locks.Busy:
            return None
        return _mark(await redis().get(self.seen))

    async def saw(self) -> None:
        """OCC's session holds the conversation up to this run now: move the mark, but never back (a run made
        earlier can answer last). `loop` calls it only after OCC sent an event, so a request that got no answer
        leaves no mark and the next run sends the same history again."""
        if self.seen:
            key, self.seen = self.seen, None
            when = getattr(self.ctx, "created_at", None) or datetime.now(UTC)
            with contextlib.suppress(Exception):  # Redis down: the next run sends the history once more
                if _newer(when, _mark(await redis().get(key))):
                    await redis().set(key, when.isoformat(), ex=SEEN_TTL_S)

    # ---------- one request ----------
    async def request(self, body: dict, reply: Reply) -> Reply:
        ctx = self.ctx
        key = getattr(ctx.route, "api_key", None)  # masked in every error text of this call (utils/occ.py)
        async for event in occ.client().chat(self.agent_id, body, secrets=(key,)):
            self.answered = True  # an error before the first event raises above: it stays False
            for choice in _choices(event):
                delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
                if isinstance(text := delta.get("content"), str) and text:
                    if self.gap:  # not glued to the answer before the tool round or the queued message
                        self.gap = False
                        if ctx.output:
                            ctx.output.append(GAP)
                            await ctx.emit("delta", {"text": GAP})
                    reply.text.append(text)
                    ctx.output.append(text)
                    await ctx.emit("delta", {"text": text})
                for tc in delta.get("tool_calls") or []:
                    if isinstance(tc, dict):
                        reply.add_call(tc)
                if choice.get("finish_reason"):
                    reply.finish = str(choice["finish_reason"])
        return reply

    async def turn(self, messages: list[dict]) -> Reply | None:
        """One request while the control queue is watched. None: stop or pause cancelled it."""
        reply = Reply()
        task = asyncio.create_task(self.request(self.body(messages), reply))
        ctl: asyncio.Task | None = None
        try:
            while True:
                ctl = asyncio.create_task(self.ctx.control.queue.get())
                done, _ = await asyncio.wait({task, ctl}, return_when=asyncio.FIRST_COMPLETED)
                if ctl in done:
                    msg = ctl.result()
                    if msg.get("type") in ("stop", "pause"):
                        await _cancel(task)
                        await self.said(reply)  # what came before the cut stays in the run
                        await self.on_control(msg)  # stop raises Stopped
                        return None
                    await self.on_control(msg)
                if task in done:
                    return task.result()
        finally:
            if ctl is not None and not ctl.done():
                ctl.cancel()
            if not task.done():
                await _cancel(task)

    async def said(self, reply: Reply, tool_round: bool = False) -> str:
        """Store a finished (or cut) answer's text once: the `message` event, and the transcript unless a tool
        round carries it."""
        text = "".join(reply.text)
        if text:
            await self.ctx.emit("message", {"text": text})
            if not tool_round:
                self.transcript.append({"role": "assistant", "content": text})
        return text

    async def after(self, reply: Reply) -> list[dict] | None:
        """A finished answer: run its tool calls → the next request's messages; None when the turn is done."""
        calls = [reply.calls[i] for i in sorted(reply.calls)]
        tool_round = bool(calls) and reply.finish != "length"  # a cut answer's calls are incomplete
        text = await self.said(reply, tool_round)
        if not tool_round:
            return None
        limit = self.ctx.tool_ctx.max_calls
        if self.over:  # it saw the limit errors and asked again: end here, not at the harness timeout
            raise tool_bridge.ToolLimit(limit)
        sent, results = [], []
        self.in_round = True
        try:
            for c in calls:
                await self.hold()  # a stop ends the run here; a pause waits here, before the next call
                cid, args = c["id"] or f"call_{uuid.uuid4().hex[:24]}", "".join(c["arguments"])
                sent.append(
                    {"id": cid, "type": "function", "function": {"name": c["name"], "arguments": args}}
                )
                out = await self.tool({"name": local_name(c["name"]), "call_id": cid, "arguments": args})
                results.append(tool_message(out))
        finally:
            self.in_round = False
        self.over = self.ctx.tool_ctx.over_limit  # a call was answered with the limit error: it has been told
        self.gap = True
        return [{"role": "assistant", "content": text, "tool_calls": sent}, *results]

    async def tool(self, call: dict) -> dict:
        """One tool call while the control queue is watched. A pause waits for a tool that already works."""
        control, out, again = self.ctx.control, None, False
        while out is None:
            job = asyncio.create_task(run_tool(self.ctx, call, again))
            try:
                msg = await control.watch(job, self.on_control)
                with contextlib.suppress(Paused):
                    out = await job
            finally:
                control.watching = control.pausing = False
                await _cancel(job)
            if msg:
                await self.on_control(msg)
            await self.hold()
            again = True
        return out

    # ---------- live control ----------
    async def on_control(self, msg: dict) -> None:
        t, ctx = msg.get("type"), self.ctx
        if t == "stop":
            raise Stopped("stopped by user")
        if t == "pause" and not self.paused:
            self.paused = True
            await ctx.set_status("paused")
            await ctx.emit("run.paused", {"by": msg.get("by")})
        elif t == "resume" and self.paused:
            self.paused = False
            await ctx.set_status("running")
            await ctx.emit("run.resumed", {"by": msg.get("by")})
            # a tool round (running, or its results not sent yet) goes first; queued messages wait for its end
            if self.next is None and not self.in_round:
                self.gap = self.gap or bool(self.queued)
                self.next = [user("\n\n".join(self.queued) or CONTINUE)]
                self.queued.clear()
        elif t == "message":
            text = str(msg.get("text") or "")
            await ctx.emit("user.message", {"text": text, "by": msg.get("by"), "queued": True})
            self.queued.append(text)

    async def hold(self) -> None:
        """Handle the control messages that arrived, then wait here while the run is paused. Stop raises."""
        control = self.ctx.control
        for msg in control.pending():
            await self.on_control(msg)
        while self.paused:
            await self.on_control(await control.queue.get())
        if control.stopped.is_set():
            raise Stopped("stopped by user")

    async def loop(self) -> None:
        """Until an answer ends without tool calls, nothing is queued and the run is not paused."""
        async with self.first:  # the first-request lock (`alone`) never outlives the run
            self.next = [*await self.history(), user(self.ctx.prompt.input)]
            while True:
                await self.hold()
                if self.next is None:
                    if not self.queued:
                        return
                    self.next, self.gap = [user("\n\n".join(self.queued))], True
                    self.queued.clear()
                messages, self.next = self.next, None
                try:
                    reply = await self.turn(messages)
                finally:
                    if self.answered:  # also when it was cut: a stop, a pause, an error, the timeout
                        await self.saw()
                    await self.first.aclose()  # the next run of this conversation may send its first request
                if reply is not None:
                    self.next = await self.after(reply)


def _resync(route: Any, agent_id: str) -> None:
    """The Agent is gone or stopped outside DoubleA: sync its workspace once this run's lease has ended, so the
    next run finds or deploys it. Without this every run fails until the next reconcile."""
    if not (ws_key := getattr(route, "ws_key", None)):
        return
    try:
        occ_agents.schedule(ws_key, wait_for=[agent_id])
    except Exception as e:  # noqa: BLE001  (the reconcile loop repairs it later)
        log.warning("could not schedule a sync of %s: %s", ws_key, type(e).__name__)


async def execute(ctx: RunContext) -> None:
    if not getattr(ctx.route, "agent_id", None):
        raise RuntimeError("no OpenClaw Enterprise agent was picked for this run: try again")
    run = OceRun(ctx)
    try:
        await run.loop()
    except occ.NotConnected:
        raise
    except occ.OccError as e:
        if e.status in (404, 503):
            _resync(ctx.route, run.agent_id)
            if not run.answered and explain(e) == BY_STATUS[e.status]:  # nothing was asked yet: a task waits
                raise occ_agents.away(e.status) from None
        raise RuntimeError(ctx.redactor.text(explain(e))) from None


async def run_tool(ctx: RunContext, call: dict, again: bool = False) -> dict:
    """`call`: {"name", "call_id", "arguments" (JSON text)} → {"type": "function_call_output", "call_id", "output"}.

    A call the person declined counts against the tool call limit like every other call. Once the limit is used
    up nobody is asked any more: the call will not run, and `tools.call` answers it with the limit error.
    `Paused`: it did not run and does not count; `again` is for the same call after the pause."""
    name, call_id, tc = call.get("name", ""), call.get("call_id", ""), ctx.tool_ctx
    if not again:
        await ctx.emit("tool.call", {"call_id": call_id, "name": name, "arguments": call.get("arguments")})
    decision, calls = None, tc.calls
    if tc.calls < tc.max_calls:
        decision = await approval.gate(ctx, name, call.get("arguments"))  # "Ask before actions" (R82)
    if decision is not None and decision not in approval.ACCEPT:
        tc.calls += 1
        ok, result = False, {"error": "the person did not approve this action", "decision": decision}
    else:
        try:
            ok, result = await tool_bridge.call(tc, ctx.tools, name, call.get("arguments"))
        except Paused:
            tc.calls = calls
            raise
    worked = ok and not (isinstance(result, dict) and result.get("error"))
    await ctx.emit("tool.result", {"call_id": call_id, "name": name, "ok": worked, "result": result})
    return {"type": "function_call_output", "call_id": call_id, "output": json.dumps(result, default=str)}
