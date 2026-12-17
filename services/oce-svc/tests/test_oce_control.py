"""Live control of a run on OpenClaw Enterprise (R55, runners/oce.py): stop, pause, resume, messages, and what a
person's wait does to the harness timeout. OCC is a stub client whose stream holds where a script has an
asyncio.Event (tests/fake_run.py); work-svc is faked.
"""

import asyncio

import pytest
from app.features import tools
from app.runners import base, oce
from app.runners.base import Stopped

from . import fake_occ_chat as fc
from .fake_run import SYSTEM, drive, install, make_ctx, stub


@pytest.fixture(autouse=True)
def env(monkeypatch):
    return install(monkeypatch)


class Work(list):
    """work-svc: the recorded tool calls; with a `gate` set, every call waits for it."""

    gate: asyncio.Event | None = None


@pytest.fixture
def work(monkeypatch):
    calls = Work()

    async def as_agent(method, _token, **kw):
        calls.append((method, kw))
        if calls.gate is not None:
            await calls.gate.wait()
        return {"ok": True}

    monkeypatch.setattr(tools.clients, "as_agent", as_agent)
    return calls


def comment(n: int) -> tuple:
    return ("issues_comment", {"issue_id": "i1", "body": f"note {n}"}, f"c{n}")


def test_stop_cancels_the_open_request(monkeypatch):
    s = stub(monkeypatch, [*fc.text("Thinking"), asyncio.Event()])
    ctx = make_ctx()
    with pytest.raises(Stopped):
        drive(ctx, ("delta", {"type": "stop", "by": "u1"}))
    assert s.cancelled == 1 and ctx.emit.of("message") == [{"text": "Thinking"}]


def test_pause_cancels_and_resume_continues(monkeypatch):
    s = stub(monkeypatch, [*fc.text("Part"), asyncio.Event()], fc.reply(" two"))
    ctx = make_ctx()
    drive(ctx, ("delta", {"type": "pause", "by": "u1"}), ("run.paused", {"type": "resume", "by": "u1"}))
    assert s.cancelled == 1 and ctx.statuses == ["paused", "running"] and ctx.text == "Part two"
    assert s.bodies[1]["messages"] == [SYSTEM, {"role": "user", "content": oce.CONTINUE}]
    assert s.bodies[1]["user"] == s.bodies[0]["user"]


def test_a_message_while_paused_is_what_resume_sends(monkeypatch):
    s = stub(monkeypatch, [*fc.text("Part"), asyncio.Event()], fc.reply("ok"))
    ctx = make_ctx()
    drive(ctx, ("delta", {"type": "pause"}), ("run.paused", {"type": "message", "text": "Use staging", "by": "u1"}),
          ("user.message", {"type": "resume"}))  # fmt: skip
    assert s.bodies[1]["messages"] == [SYSTEM, {"role": "user", "content": "Use staging"}]
    assert ctx.text == "Part\n\nok", "the answer to a new message is not glued to the cut one"


def test_a_message_mid_answer_waits_for_the_next_turn(monkeypatch):
    gate = asyncio.Event()
    s = stub(monkeypatch, [*fc.text("Working"), gate, fc.finish("stop")], fc.reply("Also done"))
    ctx = make_ctx()
    drive(ctx, ("delta", {"type": "message", "text": "check B", "by": "u1"}), ("user.message", gate.set))
    assert ctx.emit.of("user.message") == [{"text": "check B", "by": "u1", "queued": True}]
    assert s.bodies[1]["messages"] == [SYSTEM, {"role": "user", "content": "check B"}] and s.cancelled == 0
    assert ctx.emit.of("message") == [{"text": "Working"}, {"text": "Also done"}]
    assert ctx.text == "Working\n\nAlso done"


def test_answers_around_a_tool_round_are_not_glued(monkeypatch, work):
    """OUTPUT-GLUED-ACROSS-TURNS: the stored output was "Let me look.Both open."."""
    look = ("issues_get", {"issue_id": "a"}, "c1")
    stub(
        monkeypatch,
        fc.tool_turn(look, preamble="Let me look."),
        fc.tool_turn(look),
        fc.reply("Both ", "open."),
    )
    ctx = make_ctx()
    drive(ctx)
    assert ctx.text == "Let me look.\n\nBoth open."
    assert [d["text"] for d in ctx.emit.of("delta")] == ["Let me look.", "\n\n", "Both ", "open."]
    assert ctx.emit.of("message") == [{"text": "Let me look."}, {"text": "Both open."}]


def test_a_pause_holds_the_tool_calls_that_have_not_started(monkeypatch, work):
    """PAUSE-DOES-NOT-HOLD-TOOLS: before, all three comments were posted and only then the run paused."""
    gate, seen = asyncio.Event(), {}
    work.gate = gate
    s = stub(
        monkeypatch,
        fc.tool_turn(comment(1), comment(2), comment(3)),
        fc.reply("Posted."),
        fc.reply("Tagged."),
    )
    ctx = make_ctx()

    def paused() -> None:
        seen["calls"], seen["requests"] = len(work), len(s.bodies)
        ctx.control.dispatch({"type": "message", "text": "and tag it", "by": "u1"})
        ctx.control.dispatch({"type": "resume", "by": "u1"})

    drive(ctx, ("tool.call", {"type": "pause", "by": "u1"}), ("tool.call", gate.set), ("run.paused", paused))
    assert seen == {"calls": 1, "requests": 1}, "paused after the call that was running, before the next"
    assert [kw["body"] for _, kw in work] == ["note 1", "note 2", "note 3"] and ctx.statuses == [
        "paused",
        "running",
    ]
    results = s.bodies[1]["messages"]
    assert [m["role"] for m in results] == [
        "system",
        "assistant",
        "tool",
        "tool",
        "tool",
    ], "the round is whole"
    assert s.bodies[2]["messages"] == [
        SYSTEM,
        {"role": "user", "content": "and tag it"},
    ], "queued until its end"
    assert len(s.bodies) == 3


def test_a_stop_in_a_tool_round_runs_no_further_call(monkeypatch, work):
    gate = asyncio.Event()
    work.gate = gate
    s = stub(monkeypatch, fc.tool_turn(comment(1), comment(2)), fc.reply("never sent"))
    ctx = make_ctx()
    with pytest.raises(Stopped):
        drive(ctx, ("tool.call", {"type": "stop", "by": "u1"}), ("tool.call", gate.set))
    assert len(work) == 1 and len(s.bodies) == 1


# ---------- the harness timeout does not count a person's time (TIMEOUT-CUTS-APPROVAL-WAIT) ----------
def test_waiting_for_a_person_holds_the_timeout():
    ctx = make_ctx()

    async def go(first: str) -> None:
        async with asyncio.timeout(0.05) as ctx.deadline:
            await ctx.set_status(first)  # an approval card is shown, or the person pressed Pause
            await asyncio.sleep(0.15)  # three times the timeout
            await ctx.set_status("running")
            assert ctx.held is None and 0 < ctx.deadline.when() - asyncio.get_running_loop().time() <= 0.05
            await asyncio.sleep(0.01)

    asyncio.run(go("waiting"))
    asyncio.run(go("paused"))


def test_the_agents_own_time_still_times_out(monkeypatch):
    ctx = make_ctx()

    async def go() -> None:
        async with asyncio.timeout(0.05) as ctx.deadline:
            await ctx.set_status("paused")
            await asyncio.sleep(0.03)
            await ctx.set_status("running")  # 0.05 s are left again
            await asyncio.sleep(0.5)

    with pytest.raises(TimeoutError):
        asyncio.run(go())
    monkeypatch.setattr(base, "HOLD_MAX_S", 0.05)  # a pause nobody ends

    async def forgotten() -> None:
        async with asyncio.timeout(5) as ctx.deadline:
            await ctx.set_status("paused")
            await asyncio.sleep(0.5)

    with pytest.raises(TimeoutError):
        asyncio.run(forgotten())
    asyncio.run(ctx.set_status("running"))  # after the timeout block ended: no error
