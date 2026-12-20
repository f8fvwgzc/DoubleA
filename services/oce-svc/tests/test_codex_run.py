"""How one Codex run ends, also when a part of it fails (app/runners/codex.py)."""

import asyncio
import contextlib
import uuid
from types import SimpleNamespace

import pytest
from app.runners import approval, codex
from app.runners.base import Stopped

from .test_codex_threads import ctx_for


def a_run(events: list) -> codex.CodexRun:
    run = codex.CodexRun(ctx_for(uuid.uuid4(), None, "m", events))
    run.server = SimpleNamespace(closed=asyncio.Event(), stderr=["out of memory"])
    return run


def test_a_turn_is_done_also_when_its_event_is_lost():
    async def main():
        run = a_run([])

        async def away(kind, data):
            raise ConnectionError("Redis is away")

        run.ctx.emit = away
        with contextlib.suppress(ConnectionError):
            await run.on_notify("turn/completed", {"turn": {"id": "t", "status": "completed"}})
        await asyncio.wait_for(run.loop(), 1)

    asyncio.run(main())


@pytest.mark.parametrize("paused", [True, False])
def test_a_sandbox_that_dies_ends_the_run(paused):
    async def main():
        run = a_run([])
        run.paused = paused
        if paused:  # its turn was interrupted
            run.turn_done.set()
        run.server.closed.set()
        with pytest.raises(RuntimeError, match="sandbox exited: out of memory"):
            await asyncio.wait_for(run.loop(), 1)

    asyncio.run(main())


@pytest.mark.parametrize(("paused", "end"), [(False, "running"), (True, "paused")])
def test_a_command_waits_for_a_person(monkeypatch, paused, end):
    async def main():
        run, asked, states = a_run([]), [], []

        async def ask(ctx, kind, request, text):
            asked.append((kind, request["command"], text))
            run.paused = paused  # while the person thinks
            await ctx.set_status("running")
            return "accept"

        async def on_status(status):
            states.append(status)

        monkeypatch.setattr(approval, "ask", ask)
        run.ctx.on_status = on_status
        run.ctx.redactor.add("secret-value-1")
        got = await run.on_request("item/commandExecution/requestApproval", {"command": "x secret-value-1"})
        assert got == {"decision": "accept"} and states[-1] == end
        assert asked == [("command", "x [redacted]", "x [redacted]")]

        async def stopped(*_):
            raise Stopped("stopped by user")

        monkeypatch.setattr(approval, "ask", stopped)
        run.paused = False
        assert await run.on_request("item/fileChange/requestApproval", {}) == {"decision": "cancel"}

    asyncio.run(main())


@pytest.mark.parametrize("ended", [True, False])
def test_a_pause_closes_what_a_person_was_asked(ended):
    """Also an approval of /mcp, which sets the status itself; `ended`: the turn is over before the answer to it."""

    async def main():
        run, states, sent = a_run([]), [], []

        async def on_status(status):
            states.append(status)

        async def request(method, params, wait_s=0):
            sent.append(method)
            if method == "turn/interrupt" and ended:
                run.turn_done.set()
            return {"turn": {"id": "t2"}}

        async def ask(name: str) -> str:
            said = await run.ctx.control.wait_approval(name, 5)
            await run.ctx.set_status("running")
            if name == "open":
                run.turn_done.set()
            return said

        run.ctx.on_status, run.server.request, run.turn_id = on_status, request, "t1"
        run.box = SimpleNamespace(policy=dict)
        open_ = asyncio.create_task(ask("open"))
        await asyncio.sleep(0)
        await run.on_control({"type": "pause"})
        assert await asyncio.wait_for(open_, 1) == "cancel" and states[-1] == "paused"
        assert await run.on_request("item/fileChange/requestApproval", {}) == {"decision": "cancel"}
        late = asyncio.create_task(ask("late"))
        await asyncio.sleep(0)
        await run.on_control({"type": "resume"})
        assert await asyncio.wait_for(late, 1) == "cancel" and states[-1] == "running"
        assert sent == ["turn/interrupt", "turn/start"]

    asyncio.run(main())
