"""Tool filter (R24, R35): a run sees only the tools its Cedar rules allow. Also the designer gate (R32, R90),
the tool call limit and where proposed tasks land."""

import asyncio
import json
import uuid

import pytest
from app.features import proposals, runs, tools
from doublea_common.jsonrpc import RpcError


def names(rules: dict, designer: bool | None = False) -> set[str]:
    return {t.name for t in tools.available(rules, designer)}


def test_no_rules_no_tools():
    assert names({}) == set()


def test_read_tools_need_context_read():
    assert names({"tools_allow": ["context_read"]}) == {"issues_get", "issues_list", "context_issue", "teams_list",
                                                        "teams_get", "projects_list", "tasks_list",
                                                        "knowledge_search", "graph_neighbors"}  # fmt: skip


def test_write_tools_follow_actions():
    got = names({"tools_allow": [], "actions": ["comment.create", "task.write"]})
    assert got == {"issues_comment", "tasks_propose"}
    assert "artifacts_save" in names({"actions": ["artifact.create"]})


def test_agents_propose_is_for_an_agent_with_the_flag():
    """The designer gate (R90): the flag and Cedar's context_read. The agent's key and kind are not asked."""
    rules = {"tools_allow": ["context_read"]}
    assert "agents_propose" not in names(rules), "an ordinary agent without the flag"
    assert "agents_propose" not in names(rules, designer=None), "a registry row with no value"
    assert "agents_propose" in names(rules, designer=True), "an ordinary agent with the flag"
    assert "agents_propose" not in names({}, designer=True), "still needs context_read"
    assert "agents_propose" not in names({"actions": ["task.write"], "tools_allow": ["web_search"]}, True)
    # the flag adds this one tool and nothing else
    assert names(rules, designer=True) - names(rules) == {"agents_propose"}


def test_agents_propose_no_longer_names_the_orchestrator():
    t = tools.BY_NAME["agents_propose"]
    assert t.gate == ("designer", "")
    assert "orchestrator" not in t.description.lower()
    assert "can_propose_agents" not in json.dumps(t.parameters), "the model cannot ask for the flag"
    assert all(spec.gate[0] in ("tool", "action", "designer") for spec in tools.TOOLS)


def ctx(max_calls: int = 5, kind: str = "propose", key: str = "planner") -> tools.ToolCtx:
    return tools.ToolCtx(uuid.uuid4(), str(uuid.uuid4()), key, str(uuid.uuid4()), "tok", kind, {},
                         max_calls=max_calls)  # fmt: skip


def test_call_refuses_filtered_tools():
    allowed = tools.available({"actions": ["task.write"]})
    c = ctx()
    ok, out = asyncio.run(tools.call(c, allowed, "issues_comment", {"issue_id": "x", "body": "hi"}))
    assert not ok and "not available" in out["error"] and not tools.is_limit(out)
    ok, out = asyncio.run(tools.call(c, allowed, "tasks_propose", '{"tasks": [{"title": "Write tests"}]}'))
    assert ok and c.result["tasks"][0]["title"] == "Write tests"
    assert c.calls == 2 and not c.over_limit


def test_tool_limit_is_a_clear_signal():
    """TOOL-LIMIT-NOT-A-STOP: a call over the limit runs nothing and says so in a shape the runner can read."""
    allowed = tools.available({"actions": ["task.write"]})
    c = ctx(max_calls=1)
    ok, _ = asyncio.run(tools.call(c, allowed, "tasks_propose", {"tasks": [{"title": "One"}]}))
    assert ok and not c.over_limit, "the last allowed call is not over the limit"
    ok, out = asyncio.run(tools.call(c, allowed, "tasks_propose", {"tasks": [{"title": "Two"}]}))
    assert not ok and c.over_limit and tools.is_limit(out)
    assert out == {"error": "tool call limit reached (1): answer now with what you have, do not call more tools",
                   "limit_reached": True, "max_tool_calls": 1}  # fmt: skip
    assert out == tools.limit_error(1)
    assert c.result["tasks"] == [{"title": "One", "description": None, "estimate": None}], "nothing ran"
    assert not tools.is_limit({"error": "tool 'x' is not available to you in this run"})
    assert not tools.is_limit("tool call limit reached") and not tools.is_limit(None)


def test_unknown_tools_count_against_the_limit():
    """Before: a call to an unknown tool returned before it was counted, so it never reached the limit."""
    c = ctx(max_calls=2)
    outs = [asyncio.run(tools.call(c, [], "nope", {}))[1] for _ in range(4)]
    assert c.calls == 4 and c.over_limit
    assert ["not available" in o["error"] for o in outs] == [True, True, False, False]
    assert [tools.is_limit(o) for o in outs] == [False, False, True, True]


def test_tool_limit_error_for_the_runner():
    """What a runner raises to end the turn: a RuntimeError whose text starts with the fixed words."""
    e = tools.ToolLimit(20)
    assert isinstance(e, RuntimeError) and str(e) == "tool call limit reached (20)" and e.max_calls == 20
    assert str(e).startswith(tools.LIMIT_TEXT) and tools.limit_error(20)["error"].startswith(tools.LIMIT_TEXT)


def test_proposals_land_in_the_shared_run_result(monkeypatch):
    """PROPOSE-TASKS-LOST: tools write into the dict they were given and never replace it, so execute.py can
    hand RunContext the same dict (`result=tool_ctx.result`) and the tasks reach run.result."""
    shared: dict = {}
    c = tools.ToolCtx(uuid.uuid4(), str(uuid.uuid4()), "planner", str(uuid.uuid4()), "tok", "propose", {},
                      result=shared)  # fmt: skip

    async def create(_ctx, a):
        return {"id": f"p-{a['key']}"}

    monkeypatch.setattr(proposals, "create", create)
    allowed = tools.available({"actions": ["task.write"], "tools_allow": ["context_read"]}, True)
    ok, out = asyncio.run(tools.call(c, allowed, "tasks_propose", {"tasks": [{"title": "A", "estimate": 3}]}))
    assert ok and out["proposed"] == 1
    for key in ("reviewer", "tester"):
        args = {"key": key, "name": key, "role": "r"}
        ok, out = asyncio.run(tools.call(c, allowed, "agents_propose", args))
        assert ok and out["proposal_id"] == f"p-{key}"
    assert c.result is shared
    assert shared == {"tasks": [{"title": "A", "description": None, "estimate": 3}],
                      "agent_proposals": ["p-reviewer", "p-tester"]}  # fmt: skip


def test_tasks_propose_survives_bad_shapes():
    allowed = tools.available({"actions": ["task.write"]})
    c = ctx()
    odd = ["just text", None, {"title": "  "}, {"title": "Real", "estimate": True, "description": 7}]
    bad = {"tasks": odd}
    ok, out = asyncio.run(tools.call(c, allowed, "tasks_propose", bad))
    assert ok and out["proposed"] == 1
    assert c.result["tasks"] == [{"title": "Real", "description": "7", "estimate": None}]
    ok, out = asyncio.run(tools.call(c, allowed, "tasks_propose", {"tasks": {"title": "not a list"}}))
    assert not ok and "list" in out["error"]
    assert c.result["tasks"][0]["title"] == "Real", "a refused call changes nothing"


def test_call_wants_an_object():
    allowed = tools.available({"actions": ["task.write"]})
    ok, out = asyncio.run(tools.call(ctx(), allowed, "tasks_propose", "[1, 2]"))
    assert not ok and "object" in out["error"]


def test_call_rejects_bad_json():
    allowed = tools.available({"actions": ["task.write"]})
    ok, out = asyncio.run(tools.call(ctx(), allowed, "tasks_propose", "{not json"))
    assert not ok and "JSON" in out["error"]


def test_specs_render_for_both_runners():
    t = tools.BY_NAME["issues_get"]
    chat = t.chat()  # OpenClaw Enterprise (Chat Completions)
    assert chat == {"type": "function", "function": {"name": "issues_get", "description": t.description,
                                                     "parameters": t.parameters}}  # fmt: skip
    assert chat["function"]["parameters"]["required"] == ["issue_id"]
    assert t.mcp()["inputSchema"] == t.parameters  # Codex (/mcp)
    assert t.openai()["type"] == "function" and t.openai()["name"] == "issues_get"


def test_agents_propose_wants_team_ids_not_keys():
    """work-svc cannot accept a proposal naming teams it cannot find, so a team key fails here, back to the model."""
    with pytest.raises(RpcError) as e:
        asyncio.run(proposals.create(ctx(), {"key": "reviewer", "name": "Reviewer", "team_ids": ["ENG"]}))
    assert e.value.code == -32602 and "uuid" in e.value.message


def test_agents_propose_refuses_the_reserved_key():
    for key in ("orchestrator", "Orchestrator", " orchestrator! "):
        with pytest.raises(RpcError) as e:
            asyncio.run(proposals.create(ctx(), {"key": key, "name": "Boss"}))
        assert e.value.code == -32602 and "orchestrator" in e.value.message


def test_a_proposed_agent_never_gets_the_flag(monkeypatch):
    """A designer of any key and kind may propose; the proposal keeps no `can_propose_agents`."""
    saved, events = [], []

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def add(self, row):
            saved.append(row)

        async def commit(self):
            pass

    async def emit(run_id, kind, data):
        events.append((kind, data))

    async def known(_db):  # the skills and the harness profiles that exist
        return set(), {"chat-safe"}

    monkeypatch.setattr(proposals, "Session", Db)
    monkeypatch.setattr(proposals, "_known", known)
    monkeypatch.setattr(proposals, "emit", emit)
    c = ctx(kind="chat", key="helper")
    d = asyncio.run(proposals.create(c, {"key": "Reviewer", "name": "Reviewer", "role": "Review code",
                                         "harness": "no-such-harness", "can_propose_agents": True}))  # fmt: skip
    assert d["key"] == "reviewer" and d["proposed_by"] == "helper" and d["harness_key"] == "chat-safe"
    assert d["workspace_id"] == c.workspace_id and d["profile"] == {"role": "Review code"}
    assert "can_propose_agents" not in d and "can_propose_agents" not in json.dumps(d)
    assert not hasattr(saved[0], "can_propose_agents")
    assert events == [("agent.proposed", {"proposal_id": d["id"], "key": "reviewer", "name": "Reviewer"})]


def test_runs_list_hides_other_peoples_private_chats_in_the_query(monkeypatch):
    seen = {}

    class Rows:
        def scalars(self):
            return []

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, q):
            seen["sql"] = str(q.compile(compile_kwargs={"literal_binds": True}))
            return Rows()

    monkeypatch.setattr(runs, "Session", Db)
    me = str(uuid.uuid4())
    asyncio.run(runs.runs_list(str(uuid.uuid4()), viewer=me, limit=500, offset=200))
    sql = seen["sql"]
    assert "issue_id" in sql and me in sql and "LIMIT 200" in sql and "OFFSET 200" in sql
