"""What the OCE runner tests share (runners/oce.py): a RunContext with in-memory parts, the event recorder, a
Redis for the session marks, the faked run history, and a stub OCC client whose stream can hang (live control).

    state = install(monkeypatch)     # state.redis, state.turns, state.later, state.asked
    ctx = make_ctx(conversation="conv-1", by="u1", revision="rev_1")
    drive(ctx, ("delta", {"type": "pause"}), ("run.paused", {"type": "resume"}))
"""

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace as NS

from app.config import settings
from app.features import tools
from app.prompts.assemble import Assembled
from app.runners import oce
from app.runners.base import Control, RunContext
from app.utils import occ, occ_locks
from app.utils.redact import Redactor

AGENT = "agt_123e4567-e89b-42d3-a456-426614174000"
WS = "01a27ee6-dd07-7604-8665-5af59696ae24"
MODEL_KEY = "gsk_custom-provider-key-0123456789"  # the workspace's model key (not shaped like an OpenAI key)
SYSTEM = {"role": "system", "content": "SYS"}
ASK = {"role": "user", "content": "Hello?"}
TURNS = [{"role": "user", "content": "Earlier?"}, {"role": "assistant", "content": "Earlier."}]
LATER = [{"role": "user", "content": "Meanwhile?"}, {"role": "assistant", "content": "Meanwhile."}]


class Events(list):
    """ctx.emit: records (type, data); `new` is set on every event."""

    def __init__(self):
        super().__init__()
        self.new = asyncio.Event()

    async def __call__(self, kind: str, data: dict | None = None) -> int:
        self.append((kind, data or {}))
        self.new.set()
        return len(self)

    def of(self, kind: str) -> list[dict]:
        return [d for k, d in self if k == kind]


class RunRedis:
    """GET / SET / DELETE: the session marks (`oce:occ:seen:<agent_id>:<label>`) and the first-request lock of a
    session without a mark (`oce:occ:seenlock:…`, utils/occ_locks.lock: SET NX PX, PEXPIRE). No TTLs here."""

    def __init__(self):
        self.data: dict[str, str] = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value, nx=False, ex=None, px=None):
        if nx and key in self.data:
            return None
        self.data[key] = value
        return True

    async def pexpire(self, key, ms):
        return int(key in self.data)

    async def delete(self, *keys):
        return sum(self.data.pop(key, None) is not None for key in keys)


def install(monkeypatch) -> NS:
    """Redis (the runner's and the lock's) and the run history faked; label mode. The fake history answers
    `turns` to a session without a mark and `later` to one with a mark (the runs made after it); `asked` records
    (conversation, by, after)."""
    state = NS(redis=RunRedis(), turns=[], later=[], asked=[])

    async def earlier_turns(_ws, conversation, _run_id, by=None, after=None):
        state.asked.append((conversation, by, after))
        return list(state.turns if after is None else state.later)

    monkeypatch.setattr(oce, "redis", lambda: state.redis)
    monkeypatch.setattr(occ_locks, "redis", lambda: state.redis)  # the first-request lock: never real Redis
    monkeypatch.setattr(oce, "earlier_turns", earlier_turns)
    monkeypatch.setattr(settings(), "oce_chat_history", "label")
    return state


def make_ctx(rules=None, mode=None, conversation=None, agent_id=AGENT, session=None, by="u1", revision=None,
             max_calls=20, created_at=None) -> RunContext:  # fmt: skip
    run_id = uuid.uuid4()
    rules = (
        {"tools_allow": ["context_read", "web_search"], "actions": ["comment.create"]}
        if rules is None
        else rules
    )
    statuses: list[str] = []

    async def on_status(s: str) -> None:
        statuses.append(s)

    trigger = {"conversation": conversation, "by": by} if conversation else {"by": by}
    ctx = RunContext(run_id=run_id, workspace_id=WS, kind="chat", agent={"key": "assistant"}, harness={},
                     prompt=Assembled(system="SYS", input="Hello?", hash="h"), tools=tools.available(rules),
                     tool_ctx=tools.ToolCtx(run_id, WS, "assistant", str(uuid.uuid4()), "tok", "chat", {},
                                            max_calls=max_calls),
                     emit=Events(), redactor=Redactor([MODEL_KEY]), control=Control(run_id),
                     session_key=session or f"ws:{WS}:agent:assistant:by:{by}:{conversation or run_id}",
                     trigger=trigger, input={"approval": mode} if mode else {},
                     route=NS(agent_id=agent_id, revision=revision, api_key=MODEL_KEY, ws_key=WS),
                     created_at=created_at or datetime.now(UTC), on_status=on_status)  # fmt: skip
    ctx.statuses = statuses
    return ctx


class Stub:
    """An OCC client whose chat stream holds where a script has an asyncio.Event (the model is still working)."""

    def __init__(self, *scripts):
        self.scripts, self.bodies, self.cancelled = list(scripts), [], 0

    async def chat(self, _agent_id, body, secrets=()):
        self.bodies.append(body)
        try:
            for item in self.scripts.pop(0):
                if isinstance(item, asyncio.Event):
                    await item.wait()
                else:
                    yield item
        except asyncio.CancelledError:
            self.cancelled += 1
            raise


def stub(monkeypatch, *scripts) -> Stub:
    s = Stub(*scripts)
    monkeypatch.setattr(occ, "client", lambda: s)
    return s


async def until(ctx, kind: str, count: int = 1) -> None:
    """Wait until the run has emitted `count` events of this kind."""
    async with asyncio.timeout(2):
        while len(ctx.emit.of(kind)) < count:
            ctx.emit.new.clear()
            await ctx.emit.new.wait()


def drive(ctx, *steps) -> None:
    """Start the run, then for each (event kind to wait for, control message or callable) do the step. A kind
    may be `(kind, count)`: wait for that many events of it."""

    async def go():
        task = asyncio.create_task(oce.execute(ctx))
        try:
            for kind, action in steps:
                await until(ctx, *(kind if isinstance(kind, tuple) else (kind,)))
                if callable(action):
                    action()
                else:
                    ctx.control.dispatch(action)
            await task
        finally:
            task.cancel()

    asyncio.run(go())
