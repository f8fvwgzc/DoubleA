"""Platform tools (R86): gates, what reaches work-svc, and "Ask before actions" for every write (chat and /mcp)."""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import mcp, platform_tools, tools
from app.features.execute import LIVE
from app.runners import approval, oce

ALL_WORK = ["team.create", "project.create", "issue.create", "issue.update", "task.write"]


def names(rules: dict) -> set[str]:
    return {t.name for t in tools.available(rules)}


def test_writes_follow_the_run_rules():
    assert names({"actions": ALL_WORK}) >= set(platform_tools.WRITES)
    assert names({"actions": ["issue.create"]}) == {"issues_create"}
    assert names({"actions": ["team.create"]}) == {"teams_create"}
    # a propose run keeps task.write only (work-svc drops the rest): it proposes, never creates
    assert names({"actions": ["task.write", "comment.create"]}) == {"tasks_propose", "issues_comment"}


def test_every_write_asks_first_and_reads_do_not():
    assert platform_tools.WRITES <= approval.ASK_FIRST
    assert not {"teams_list", "teams_get", "projects_list", "tasks_list"} & approval.ASK_FIRST


def test_specs_are_valid_tools():
    for t in tools.TOOLS:
        assert t.openai()["parameters"]["type"] == "object" and t.mcp()["inputSchema"] is t.parameters
    assert len(tools.BY_NAME) == len(tools.TOOLS), "tool names are unique"


@pytest.fixture
def work(monkeypatch):
    calls = []

    async def as_agent(method, token, **kw):
        calls.append((method, token, kw))
        return {"ok": True}

    monkeypatch.setattr(platform_tools.clients, "as_agent", as_agent)
    return calls


def ctx() -> tools.ToolCtx:
    return tools.ToolCtx(uuid.uuid4(), str(uuid.uuid4()), "assistant", str(uuid.uuid4()), "tok", "chat", {})


def run(name: str, args: dict) -> tuple[bool, object]:
    return asyncio.run(tools.call(ctx(), tools.available({"actions": ALL_WORK, "tools_allow": ["context_read"]}),
                                  name, args))  # fmt: skip


def test_creates_send_only_given_fields(work):
    run("issues_create", {"project_id": "p1", "title": "Login", "assignee_id": None, "priority": 2})
    assert work == [("issues.create", "tok", {"project_id": "p1", "title": "Login", "priority": 2})]


def test_updates_keep_explicit_nulls(work):
    run("issues_update", {"issue_id": "i1", "status": "Done", "assignee_id": None})
    assert work == [
        ("issues.update", "tok", {"issue_id": "i1", "changes": {"status": "Done", "assignee_id": None}})
    ]


def test_team_and_project_and_task_methods(work):
    run("teams_create", {"name": "Mobile", "key": "MOB"})
    run("projects_create", {"team_id": "t1", "name": "App"})
    run("tasks_create", {"issue_id": "i1", "title": "Write tests"})
    run("tasks_update", {"task_id": "k1", "status": "Done"})
    run("teams_get", {"team_id": "t1"})
    assert [(m, kw) for m, _, kw in work] == [
        ("teams.create", {"name": "Mobile", "key": "MOB"}),
        ("projects.create", {"team_id": "t1", "name": "App"}),
        ("tasks.create", {"issue_id": "i1", "title": "Write tests"}),
        ("tasks.update", {"task_id": "k1", "changes": {"status": "Done"}}),
        ("teams.get", {"team_id": "t1"}),
    ]


def test_summaries_say_what_will_happen():
    assert platform_tools.summary("teams_create", {"name": "Mobile", "key": "MOB"}) == (
        "Create the team “Mobile” (MOB); you will own it"
    )
    assert approval.summary("issues_create", {"title": "Login"}) == "Create the issue “Login”"
    assert approval.summary("issues_update", {"issue_id": "i", "status": "Done", "assignee_id": None}) == (
        "Change the issue: status → Done, assignee_id → none"
    )


# ---------- "Ask before actions" in a chat (OpenClaw Enterprise runs) ----------
class Chat:
    def __init__(self, mode: str) -> None:
        self.input, self.approved_tools = {"approval": mode}, set()
        self.redactor = NS(value=lambda v: v)
        self.tools = tools.available({"actions": ALL_WORK})
        self.tool_ctx = ctx()
        self.events: list = []

    async def emit(self, kind: str, data: dict) -> None:
        self.events.append((kind, data))


@pytest.fixture
def asked(monkeypatch):
    state = {"answers": [], "asked": []}

    async def ask(_ctx, kind, request, text):
        state["asked"].append((request["tool"], text))
        return state["answers"].pop(0)

    monkeypatch.setattr(approval, "ask", ask)
    return state


def chat_call(c: Chat, name: str, args: dict) -> dict:
    out = asyncio.run(oce.run_tool(c, {"name": name, "call_id": "c1", "arguments": json.dumps(args)}))
    return json.loads(out["output"])


def test_ask_chat_asks_before_creating(asked, work):
    c = Chat("ask")
    asked["answers"] = ["decline"]
    out = chat_call(c, "projects_create", {"team_id": "t1", "name": "App"})
    assert out["error"] == "the person did not approve this action" and work == []
    assert asked["asked"] == [("projects_create", "Create the project “App”")]
    asked["answers"] = ["accept"]
    assert chat_call(c, "issues_create", {"project_id": "p1", "title": "Login"}) == {"ok": True}
    assert [m for m, _, _ in work] == ["issues.create"]


def test_auto_chat_does_not_ask(asked, work):
    chat_call(Chat("auto"), "teams_create", {"name": "Mobile", "key": "MOB"})
    assert asked["asked"] == [] and [m for m, _, _ in work] == ["teams.create"]


# ---------- the same on the Codex /mcp bridge ----------
def mcp_call(rid: str, name: str, args: dict) -> dict:
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    return asyncio.run(mcp._one(msg, rid))["result"]


def test_mcp_asks_in_an_ask_chat(asked, work):
    rid = str(uuid.uuid4())
    chat = Chat("ask")
    LIVE[rid] = chat
    try:
        asked["answers"] = ["decline"]
        res = mcp_call(rid, "issues_create", {"project_id": "p1", "title": "Login"})
        assert res["isError"] and "did not approve" in res["content"][0]["text"] and work == []
        asked["answers"] = ["accept"]
        assert not mcp_call(rid, "issues_create", {"project_id": "p1", "title": "Login"})["isError"]
        assert len(work) == 1
    finally:
        LIVE.pop(rid, None)


def test_mcp_refuses_a_write_it_cannot_ask_for(monkeypatch, work):
    """Another instance runs this ask chat: only that one can ask the person, so this one refuses."""
    run_row = NS(input={"approval": "ask"})

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, _model, _id):
            return run_row

    monkeypatch.setattr(mcp, "Session", Db)
    assert asyncio.run(mcp._ask_first(str(uuid.uuid4()), "issues_create", {}))["error"].startswith(
        "this action"
    )
    run_row.input = {"approval": "auto"}
    assert asyncio.run(mcp._ask_first(str(uuid.uuid4()), "issues_create", {})) is None
    assert asyncio.run(mcp._ask_first(str(uuid.uuid4()), "teams_list", {})) is None
