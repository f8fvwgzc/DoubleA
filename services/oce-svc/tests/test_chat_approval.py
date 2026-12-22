"""R82: "Ask before actions" / "Approve on my behalf" in chat runs, the chat's context, and its skills."""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import execute, tools
from app.runners import approval, oce
from app.runners.base import Control, Stopped
from sqlalchemy.dialects import postgresql


class Ctx:
    """The parts of RunContext the gate and `_run_tool` use."""

    def __init__(self, mode: str | None, actions=("comment.create",)) -> None:
        self.input, self.trigger = {"approval": mode} if mode else {}, {}
        self.approved_tools: set[str] = set()
        self.redactor = NS(value=lambda v: v)
        self.space = None  # a DoubleA workspace
        self.tools = tools.available({"actions": list(actions), "tools_allow": ["context_read"]})
        self.tool_ctx = tools.ToolCtx(uuid.uuid4(), str(uuid.uuid4()), "assistant", str(uuid.uuid4()), "tok",
                                      "chat", {})  # fmt: skip
        self.events: list[tuple[str, dict]] = []
        self.emitted = asyncio.Event()

    async def emit(self, kind: str, data: dict) -> None:
        self.events.append((kind, data))
        self.emitted.set()


@pytest.fixture
def asked(monkeypatch):
    """`approval.ask` answers from a list; records what it was asked."""
    state = {"answers": [], "asked": []}

    async def ask(_ctx, kind, request, text):
        state["asked"].append((kind, request["tool"], text))
        return state["answers"].pop(0)

    monkeypatch.setattr(approval, "ask", ask)
    return state


@pytest.fixture
def work(monkeypatch):
    """work-svc faked: records agent tool calls (Cedar checks each one there)."""
    calls = []

    async def as_agent(method, _token, **kw):
        calls.append((method, kw))
        return {"ok": True}

    monkeypatch.setattr(tools.clients, "as_agent", as_agent)
    return calls


def call(name: str, args: dict) -> dict:
    return {"name": name, "call_id": "c1", "arguments": json.dumps(args)}


def run_tool(ctx, name, args) -> dict:
    out = asyncio.run(oce.run_tool(ctx, call(name, args)))
    return json.loads(out["output"])


def test_ask_waits_for_a_person_before_a_write(asked, work):
    ctx = Ctx("ask")
    asked["answers"] = ["decline"]
    out = run_tool(ctx, "issues_comment", {"issue_id": "i1", "body": "Shipped."})
    assert out["error"] == "the person did not approve this action" and work == []
    assert asked["asked"] == [("tool", "issues_comment", "Post a comment on the issue: “Shipped.”")]
    asked["answers"] = ["accept"]
    assert run_tool(ctx, "issues_comment", {"issue_id": "i1", "body": "Shipped."}) == {"ok": True}
    assert work == [("issues.add_agent_comment", {"issue_id": "i1", "body": "Shipped."})]


def test_accept_for_session_stops_asking_for_that_tool(asked, work):
    ctx = Ctx("ask")
    asked["answers"] = ["acceptForSession"]
    run_tool(ctx, "issues_comment", {"issue_id": "i1", "body": "a"})
    run_tool(ctx, "issues_comment", {"issue_id": "i1", "body": "b"})
    assert len(asked["asked"]) == 1 and len(work) == 2


def test_reads_and_auto_and_old_callers_do_not_ask(asked, work):
    run_tool(Ctx("ask"), "issues_get", {"issue_id": "i1"})  # reading never asks
    run_tool(Ctx("auto"), "issues_comment", {"issue_id": "i1", "body": "x"})
    run_tool(Ctx(None), "issues_comment", {"issue_id": "i1", "body": "x"})  # runs started before R82
    assert asked["asked"] == [] and [m for m, _ in work] == ["issues.get", "issues.add_agent_comment"] + [
        "issues.add_agent_comment"
    ]


def test_auto_stays_inside_cedar(asked, work):
    """Approve on my behalf: a tool Cedar did not give the run is still refused, and never reaches work-svc."""
    ctx = Ctx("auto", actions=())  # Cedar: no comment.create for this agent here
    out = run_tool(ctx, "issues_comment", {"issue_id": "i1", "body": "x"})
    assert "not available" in out["error"] and work == [] and asked["asked"] == []


class FakeSession:
    rows: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def add(self, row) -> None:
        row.id = uuid.uuid4()
        FakeSession.rows[row.id] = row

    async def get(self, _model, rid):
        return FakeSession.rows[rid]

    async def commit(self) -> None: ...


def _ask_ctx(monkeypatch):
    monkeypatch.setattr(approval, "Session", FakeSession)
    statuses = []

    async def set_status(s):
        statuses.append(s)

    ctx = Ctx("ask")
    ctx.run_id, ctx.control, ctx.set_status = uuid.uuid4(), Control(uuid.uuid4()), set_status
    return ctx, statuses


def test_ask_records_the_decision(monkeypatch):
    ctx, statuses = _ask_ctx(monkeypatch)

    async def go():
        task = asyncio.create_task(approval.ask(ctx, "tool", {"tool": "issues_comment"}, "Post a comment"))
        await ctx.emitted.wait()
        aid = ctx.events[0][1]["approval_id"]
        ctx.control.dispatch({"type": "approval", "approval_id": aid, "decision": "accept"})
        return await task

    assert asyncio.run(go()) == "accept"
    kind, data = ctx.events[0]
    assert (
        kind == "approval.needed" and data["tool"] == "issues_comment" and data["summary"] == "Post a comment"
    )
    assert ctx.events[-1][0] == "approval.resolved" and statuses == ["waiting", "running"]
    row = next(iter(FakeSession.rows.values()))
    assert (row.status, row.decision, row.kind) == ("decided", "accept", "tool")


def test_a_person_hears_of_an_approval_also_after_redis_was_away(monkeypatch):
    ctx, statuses = _ask_ctx(monkeypatch)
    monkeypatch.setattr(approval, "TELL_AGAIN_S", 0)
    emit, lost = ctx.emit, []

    async def away_first(kind, data):
        if kind == "approval.needed" and len(lost) < 2:
            lost.append(data)
            return False
        return await emit(kind, data)

    ctx.emit = away_first

    async def go():
        task = asyncio.create_task(approval.ask(ctx, "tool", {"tool": "issues_comment"}, "Post"))
        await ctx.emitted.wait()
        ctx.control.dispatch(
            {"type": "approval", "approval_id": lost[0]["approval_id"], "decision": "accept"}
        )
        return await task

    assert asyncio.run(go()) == "accept" and len(lost) == 2 and statuses == ["waiting", "running"]
    assert ctx.events[0] == ("approval.needed", lost[0])


def test_a_stop_ends_the_wait_while_redis_is_away(monkeypatch):
    ctx, _ = _ask_ctx(monkeypatch)
    monkeypatch.setattr(approval, "TELL_AGAIN_S", 0)

    async def away(_kind, _data):
        return False

    ctx.emit = away

    async def go():
        task = asyncio.create_task(approval.ask(ctx, "tool", {"tool": "issues_comment"}, "Post"))
        await asyncio.sleep(0.01)
        ctx.control.dispatch({"type": "stop"})
        return await asyncio.wait_for(task, 2)

    with pytest.raises(Stopped):
        asyncio.run(go())


def test_stop_while_waiting_ends_the_run(monkeypatch):
    ctx, _ = _ask_ctx(monkeypatch)

    async def go():
        task = asyncio.create_task(approval.ask(ctx, "tool", {"tool": "issues_comment"}, "Post"))
        await ctx.emitted.wait()
        ctx.control.dispatch({"type": "stop"})
        return await task

    with pytest.raises(Stopped):
        asyncio.run(go())
    assert ctx.events[-1] == ("approval.resolved", {"approval_id": ctx.events[0][1]["approval_id"],
                                                    "decision": "cancel"})  # fmt: skip


def test_a_run_that_ends_while_it_waits_closes_its_approval(monkeypatch):
    """TIMEOUT-CUTS-APPROVAL-WAIT: the harness timeout (or a shutdown) cancels the run inside the wait. The card
    must not stay `pending` for a run that is over."""
    ctx, statuses = _ask_ctx(monkeypatch)
    FakeSession.rows.clear()

    async def go():
        async with asyncio.timeout(0.05):  # the harness timeout of execute.py
            await approval.ask(ctx, "tool", {"tool": "issues_comment"}, "Post")

    with pytest.raises(TimeoutError):
        asyncio.run(go())
    row = next(iter(FakeSession.rows.values()))
    assert (row.status, row.decision) == ("decided", "cancel") and row.decided_at is not None
    assert ctx.events[-1] == ("approval.resolved", {"approval_id": str(row.id), "decision": "cancel"})
    assert statuses == ["waiting"] and ctx.control.approvals == {}  # nobody waits for an answer any more


def test_chat_input_carries_scope_task_and_files():
    text = execute.input_text("chat", {
        "message": "What is left?", "scope": {"project": {"id": "p1", "name": "Payments"}},
        "task": {"identifier": "ENG-4.2", "title": "Tests"},
        "attachments": [{"name": "notes.md", "content_type": "text/markdown", "size": 5, "text": "# Hi"},
                        {"name": "shot.png", "content_type": "image/png", "size": 9}]})  # fmt: skip
    assert text.startswith("What is left?") and '"Payments"' in text and "ENG-4.2" in text
    assert "## Attached file: notes.md" in text and "# Hi" in text and "only its name" in text
    assert execute.input_text("chat", {"message": "hi"}) == "hi"


def test_a_chat_adds_its_skills_to_the_agents(monkeypatch):
    seen = {}

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, model, key):
            if model is execute.Agent:
                return NS(status="active", key=key, skills=["sql"], prompt_version=1)
            return NS()

        async def scalar(self, _q):
            return None

        async def execute(self, q):
            seen["sql"] = str(q.compile(compile_kwargs={"literal_binds": True}))
            return NS(scalars=lambda: [])

    monkeypatch.setattr(execute, "Session", Db)
    monkeypatch.setattr(execute, "as_dict", lambda row: vars(row))
    run = NS(agent_key="assistant", harness_key="chat-safe", input={"skills": ["release-notes", "sql"]})
    asyncio.run(execute._load(run))
    assert "'sql', 'release-notes'" in seen["sql"]


def test_a_new_chat_session_gets_the_conversations_earlier_runs(monkeypatch):
    """History bootstrap (R88): the conversation's last succeeded runs, oldest first, as user / assistant text."""
    seen = {}
    rows = [({"message": "Second?"}, "Second."), ({"message": "First?"}, "First."), ({}, " ")]  # newest first

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, q):
            seen["sql"] = str(q.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
            return NS(all=lambda: rows)

    monkeypatch.setattr(oce, "Session", Db)
    run_id = uuid.uuid4()
    out = asyncio.run(oce.earlier_turns(str(uuid.uuid4()), "conv-1", run_id))
    assert out == [{"role": "user", "content": "First?"}, {"role": "assistant", "content": "First."},
                   {"role": "user", "content": "Second?"}, {"role": "assistant", "content": "Second."}]  # fmt: skip
    sql = seen["sql"]
    assert "'succeeded'" in sql and "'conv-1'" in sql and str(run_id) in sql and "LIMIT 20" in sql
    assert "ORDER BY oce.runs.created_at DESC" in sql and "trigger ->> 'conversation'" in sql
