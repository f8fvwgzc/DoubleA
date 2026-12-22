"""A pause while a run on OpenClaw Enterprise waits for a person (runners/oce.py, approval.py): the approval is closed,
the tool does not run, the model hears of no refusal, and after resume the call goes through its gate again.
"""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import authz, tools
from app.runners import approval, oce
from app.runners.base import Stopped

from . import fake_occ_chat as fc
from .fake_run import drive, install, make_ctx, stub

PAUSE, RESUME = {"type": "pause", "by": "u1"}, {"type": "resume", "by": "u1"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    return install(monkeypatch)


@pytest.fixture
def stored(monkeypatch):
    """The approvals of the run; `stored.on_commit` is called at every commit."""
    rows = NS(all=[], on_commit=lambda: None)

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def add(self, row) -> None:
            row.id = uuid.uuid4()
            rows.all.append(row)

        async def get(self, _model, rid):
            return next(r for r in rows.all if r.id == rid)

        async def commit(self) -> None:
            rows.on_commit()

    monkeypatch.setattr(approval, "Session", Session)
    return rows


@pytest.fixture
def work(monkeypatch):
    calls = []

    async def as_agent(_method, _token, **kw):
        calls.append(kw["body"])
        return {"ok": True}

    monkeypatch.setattr(tools.clients, "as_agent", as_agent)
    return calls


def comment(n: int) -> tuple:
    return ("issues_comment", {"issue_id": "i1", "body": f"note {n}"}, f"c{n}")


def gated(monkeypatch, by: str, says=lambda: "ask", **more):
    """A run whose tools wait for a person: `chat` asks before writes (R82), `authz` asks an authz-svc (R91)."""
    ctx = make_ctx(mode="ask" if by == "chat" else None, **more)
    ctx.checks = []

    async def check(_space, _action, _subject, _resource, context):
        ctx.checks.append(context["arguments"])
        return authz.Decision(says(), "large", "namespace")

    if by == "authz":
        monkeypatch.setattr(authz, "check", check)
        monkeypatch.setattr(authz, "agent_subject", lambda *_: {})
        ctx.tool_ctx.guard = authz.tool_guard(None, ctx)
    return ctx


def decide(ctx, decision: str, nth: int = -1):
    """A person's answer to an approval (the last one)."""
    return lambda: ctx.control.dispatch(
        {
            "type": "approval",
            "approval_id": ctx.emit.of("approval.needed")[nth]["approval_id"],
            "decision": decision,
        }
    )


def told(s) -> list[dict]:
    """What the model got for its calls."""
    return [json.loads(m["content"]) for m in s.bodies[1]["messages"] if m["role"] == "tool"]


@pytest.mark.parametrize("by", ["chat", "authz"])
def test_a_pause_closes_the_open_approval_and_the_call_is_gated_again(monkeypatch, stored, work, by):
    s = stub(monkeypatch, fc.tool_turn(comment(1), comment(2)), fc.reply("Posted."))
    ctx, seen = gated(monkeypatch, by, max_calls=2), {}

    def paused() -> None:
        seen.update(rows=[(r.status, r.decision) for r in stored.all], open=dict(ctx.control.approvals))
        decide(ctx, "accept")()  # too late: nobody waits for it
        ctx.control.dispatch(RESUME)

    drive(ctx, ("approval.needed", PAUSE), ("run.paused", paused),
          (("approval.needed", 2), decide(ctx, "accept")), (("approval.needed", 3), decide(ctx, "accept")))  # fmt: skip
    assert seen == {"rows": [("decided", "cancel")], "open": {}}
    assert work == ["note 1", "note 2"] and told(s) == [{"ok": True}] * 2
    assert ctx.statuses == ["waiting", "paused", "running", "waiting", "running", "waiting", "running"]
    assert [d["decision"] for d in ctx.emit.of("approval.resolved")] == ["cancel", "accept", "accept"]
    kinds = [k for k, _ in ctx.emit]
    assert kinds.index("approval.resolved") < kinds.index("run.paused") < kinds.index("run.resumed")
    assert [d["call_id"] for d in ctx.emit.of("tool.call")] == ["c1", "c2"], "one event for each call"
    assert ctx.tool_ctx.calls == 2 and len(ctx.checks) == (3 if by == "authz" else 0)


def test_the_authz_svc_may_answer_something_else_after_resume(monkeypatch, stored, work):
    s = stub(monkeypatch, fc.tool_turn(comment(1), comment(2)), fc.reply("Done."))
    says = iter(["ask", "allow", "deny"])
    ctx = gated(monkeypatch, "authz", lambda: next(says))
    drive(ctx, ("approval.needed", PAUSE), ("run.paused", RESUME))
    assert work == ["note 1"] and len(stored.all) == 1
    assert told(s) == [{"ok": True}, {"error": "not allowed: large", "decision": "deny"}]


def test_a_pause_before_the_approval_opens_asks_nobody(monkeypatch, stored, work):
    """It comes while the authz-svc is asked, or while the approval is stored."""
    s = stub(monkeypatch, fc.tool_turn(comment(1)), fc.reply("Posted."))
    ctx = gated(monkeypatch, "authz")
    check, first = authz.check, [True]

    async def slow(*args):
        if first and first.pop():
            ctx.control.dispatch(PAUSE)
            await asyncio.sleep(0.01)
        return await check(*args)

    monkeypatch.setattr(authz, "check", slow)
    drive(ctx, ("run.paused", RESUME), ("approval.needed", decide(ctx, "accept")))
    assert len(stored.all) == 1 and work == ["note 1"] and told(s) == [{"ok": True}]

    s = stub(monkeypatch, fc.tool_turn(comment(1)), fc.reply("Posted."))
    ctx, stored.all[:] = gated(monkeypatch, "chat"), []

    def once() -> None:
        stored.on_commit = lambda: None
        ctx.control.pause()

    stored.on_commit = once
    drive(ctx, ("approval.resolved", RESUME), (("approval.needed", 2), decide(ctx, "accept")))
    assert [r.decision for r in stored.all] == ["cancel", "accept"] and told(s) == [{"ok": True}]


def test_messages_and_a_second_pause_while_a_person_is_waited_for(monkeypatch, stored, work):
    s = stub(monkeypatch, fc.tool_turn(comment(1)), fc.reply("Posted."), fc.reply("Tagged."))
    ctx = gated(monkeypatch, "chat")
    drive(ctx, ("approval.needed", {"type": "message", "text": "and tag it", "by": "u1"}), ("user.message", PAUSE),
          ("run.paused", RESUME), (("approval.needed", 2), PAUSE), (("run.paused", 2), RESUME),
          (("approval.needed", 3), decide(ctx, "decline")))  # fmt: skip
    assert work == [] and told(s) == [
        {"error": "the person did not approve this action", "decision": "decline"}
    ]
    assert s.bodies[2]["messages"][-1] == {"role": "user", "content": "and tag it"}
    assert [r.decision for r in stored.all] == ["cancel", "cancel", "decline"]


def test_an_accept_before_the_pause_counts(monkeypatch, stored, work):
    s = stub(monkeypatch, fc.tool_turn(comment(1)), fc.reply("Posted."))
    ctx, seen = gated(monkeypatch, "chat"), []

    def both() -> None:
        decide(ctx, "accept")()
        ctx.control.dispatch(PAUSE)

    def paused() -> None:
        seen.extend(work)
        ctx.control.dispatch(RESUME)

    drive(ctx, ("approval.needed", both), ("run.paused", paused))
    assert seen == work == ["note 1"] and told(s) == [{"ok": True}] and len(stored.all) == 1


@pytest.mark.parametrize("first", [[], [{"type": "message", "text": "one more thing"}]])
def test_an_accept_right_behind_the_pause_comes_too_late(monkeypatch, stored, work, first):
    """Also when the runner has not read the pause yet: it handles a message, or both came at once."""
    s = stub(monkeypatch, fc.tool_turn(comment(1)), fc.reply("Fine."), fc.reply("Done."))
    ctx, seen = gated(monkeypatch, "chat"), []

    def burst() -> None:
        for msg in (*first, PAUSE):
            ctx.control.dispatch(msg)
        decide(ctx, "accept")()

    def paused() -> None:
        seen.extend(work)
        ctx.control.dispatch(RESUME)

    drive(ctx, ("approval.needed", burst), ("run.paused", paused),
          (("approval.needed", 2), decide(ctx, "decline")))  # fmt: skip
    assert seen == work == [] and [r.decision for r in stored.all] == ["cancel", "decline"]
    assert told(s) == [{"error": "the person did not approve this action", "decision": "decline"}]


@pytest.mark.parametrize("paused", [False, True])
def test_a_stop_ends_the_run_that_waits(monkeypatch, stored, work, paused):
    s = stub(monkeypatch, fc.tool_turn(comment(1)))
    ctx = gated(monkeypatch, "chat")
    steps = [("approval.needed", PAUSE), ("run.paused", {"type": "stop"})]
    with pytest.raises(Stopped):
        drive(ctx, *(steps if paused else [("approval.needed", {"type": "stop"})]))
    assert work == [] and len(s.bodies) == 1 and [r.decision for r in stored.all] == ["cancel"]


def test_the_harness_timeout_closes_the_approval(monkeypatch, stored, work):
    stub(monkeypatch, fc.tool_turn(comment(1)))
    ctx = gated(monkeypatch, "chat")

    async def cut() -> None:
        async with asyncio.timeout(0.05):
            await oce.execute(ctx)

    with pytest.raises(TimeoutError):
        asyncio.run(cut())
    assert [r.decision for r in stored.all] == ["cancel"] and ctx.control.approvals == {} and work == []
