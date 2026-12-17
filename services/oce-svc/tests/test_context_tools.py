"""Knowledge tools (R90): `knowledge_search` and `graph_neighbors` reach context-svc for the run's workspace and
agent, keep their limits, cut large results and turn every failure into a tool error. No network: a fake client.
"""

import asyncio
import json
import uuid

import httpx
import pytest
from app.features import context_tools, tools
from app.utils import clients
from doublea_common.jsonrpc import FORBIDDEN, METHOD_NOT_FOUND, RpcError

READ = {"tools_allow": ["context_read"]}


class FakeContext:
    """context-svc's JSON-RPC client: records the calls, answers from `answer` (a value, or an error to raise)."""

    def __init__(self, answer=None):
        self.calls: list[tuple[str, dict]] = []
        self.answer = answer

    async def call(self, method: str, params: dict | None = None):
        self.calls.append((method, params or {}))
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer(method, params) if callable(self.answer) else self.answer


@pytest.fixture
def svc(monkeypatch) -> FakeContext:
    fake = FakeContext({"q": "", "items": [], "legs": {}})
    monkeypatch.setattr(clients, "context", lambda: fake)
    return fake


def ctx(max_calls: int = 20) -> tools.ToolCtx:
    return tools.ToolCtx(uuid.uuid4(), str(uuid.uuid4()), "helper", str(uuid.uuid4()), "tok", "chat", {},
                         max_calls=max_calls)  # fmt: skip


def run(name: str, args, c: tools.ToolCtx | None = None, rules: dict | None = None) -> tuple[bool, object]:
    return asyncio.run(tools.call(c or ctx(), tools.available(READ if rules is None else rules), name, args))


def size(out) -> int:
    return len(json.dumps(out, default=str))  # what the model gets (runners/oce.py run_tool, /mcp)


# ---------- the gate ----------
def test_both_tools_need_context_read():
    assert {"knowledge_search", "graph_neighbors"} <= {t.name for t in tools.available(READ)}
    for rules in ({}, {"tools_allow": ["web_search"]}, {"actions": ["issue.update", "task.write"]}):
        assert not {"knowledge_search", "graph_neighbors"} & {t.name for t in tools.available(rules)}
    for name in ("knowledge_search", "graph_neighbors"):
        assert tools.BY_NAME[name].gate == ("tool", "context_read")


def test_without_the_gate_nothing_is_called(svc):
    ok, out = run("knowledge_search", {"query": "login"}, rules={"actions": ["task.write"]})
    assert not ok and "not available" in out["error"] and svc.calls == []
    ok, out = run("graph_neighbors", {"label": "Issue", "id": "i1"}, rules={})
    assert not ok and "not available" in out["error"] and svc.calls == []


def test_specs_have_the_tool_shape():
    for name, required in (("knowledge_search", ["query"]), ("graph_neighbors", ["label", "id"])):
        t = tools.BY_NAME[name]
        assert t.parameters["required"] == required and t.parameters["additionalProperties"] is False
        assert t.chat()["function"]["name"] == name and t.mcp()["inputSchema"] is t.parameters
        assert not {"workspace_id", "agent_id"} & set(t.parameters["properties"]), "never from the model"
    assert tools.BY_NAME["knowledge_search"].parameters["properties"]["limit"]["maximum"] == 10
    assert tools.BY_NAME["graph_neighbors"].parameters["properties"]["limit"]["maximum"] == 50


# ---------- knowledge_search ----------
def test_search_calls_context_svc_for_the_run(svc):
    svc.answer = {"q": "login bug", "legs": {"work": 3},
                  "items": [{"kind": "Issue", "id": "i1", "title": "ENG-1 Login", "score": 0.9, "legs": ["work"],
                             "snippet": None}]}  # fmt: skip
    c = ctx()
    ok, out = run("knowledge_search", {"query": "  login bug ", "kinds": ["Issue", "Comment"], "limit": 3}, c)
    assert ok
    assert svc.calls == [("context.search", {"workspace_id": c.workspace_id, "q": "login bug",
                                             "kinds": ["Issue", "Comment"], "limit": 3,
                                             "agent_id": c.agent_user_id})]  # fmt: skip
    # the hit without empty fields and without search's own bookkeeping
    assert out == {"items": [{"kind": "Issue", "id": "i1", "title": "ENG-1 Login", "score": 0.9}], "count": 1}


def test_search_takes_workspace_and_agent_from_the_run_only(svc):
    c = ctx()
    run("knowledge_search", '{"query": "x", "workspace_id": "other", "agent_id": "someone"}', c)
    sent = {"workspace_id": c.workspace_id, "q": "x", "limit": 10, "agent_id": c.agent_user_id}
    assert svc.calls[0][1] == sent


@pytest.mark.parametrize(("given", "sent"), [(None, 10), (0, 1), (-5, 1), (1, 1), (7, 7), (10, 10), (11, 10),
                                              (10_000, 10), ("4", 4), ("many", 10), (True, 10), (2.9, 2),
                                              (float("inf"), 10), ([3], 10)])  # fmt: skip
def test_search_limit_is_1_to_10(svc, given, sent):
    run("knowledge_search", {"query": "x", "limit": given})
    assert svc.calls[0][1]["limit"] == sent


def test_search_keeps_at_most_limit_results(svc):
    # a service that ignores the limit
    svc.answer = {"items": [{"id": f"i{n}", "kind": "Issue"} for n in range(40)]}
    ok, out = run("knowledge_search", {"query": "x", "limit": 99})
    assert ok and out["count"] == 10 and [r["id"] for r in out["items"]] == [f"i{n}" for n in range(10)]


def test_search_kinds_are_node_type_names(svc):
    run("knowledge_search", {"query": "x", "kinds": ["Issue", "issue; DROP", "", 7, "Issue", "Doc_2"]})
    run("knowledge_search", {"query": "x", "kinds": "Document"})
    run("knowledge_search", {"query": "x", "kinds": []})
    run("knowledge_search", {"query": "x", "kinds": {"a": 1}})
    assert [c[1].get("kinds") for c in svc.calls] == [["Issue", "Doc_2"], ["Document"], None, None]


def test_search_wants_a_query_and_cuts_a_long_one(svc):
    for args in ({}, {"query": "   "}, {"query": None}):
        ok, out = run("knowledge_search", args)
        assert not ok and "query is empty" in out["error"]
    assert svc.calls == []
    run("knowledge_search", {"query": "w" * 5000})
    assert len(svc.calls[0][1]["q"]) == 1000


def test_search_survives_odd_answers(svc):
    for answer in (None, "text", [], {"items": None}, {"items": ["text", 3, None]}, {"other": 1}):
        svc.answer = answer
        ok, out = run("knowledge_search", {"query": "x"})
        assert ok and out == {"items": [], "count": 0}


# ---------- graph_neighbors ----------
def test_neighbors_calls_context_svc_for_the_run(svc):
    svc.answer = [{"rel": "ISSUE_OF", "out": True, "label": "Team",
                   "node": {"id": "t1", "name": "Engineering", "title": None, "path": None}}]  # fmt: skip
    c = ctx()
    ok, out = run("graph_neighbors", {"label": "Issue", "id": " i1 ", "limit": 5}, c)
    assert ok
    assert svc.calls == [("context.neighbors", {"workspace_id": c.workspace_id, "label": "Issue", "id": "i1",
                                                "limit": 5, "agent_id": c.agent_user_id})]  # fmt: skip
    assert out == {"neighbors": [{"rel": "ISSUE_OF", "out": True, "label": "Team",
                                  "node": {"id": "t1", "name": "Engineering"}}], "count": 1}  # fmt: skip


@pytest.mark.parametrize(("given", "sent"), [(None, 50), (0, 1), (-1, 1), (20, 20), (50, 50), (51, 50), (500, 50),
                                              ("12", 12), ("x", 50), (False, 50)])  # fmt: skip
def test_neighbors_limit_is_1_to_50(svc, given, sent):
    svc.answer = []
    run("graph_neighbors", {"label": "Issue", "id": "i1", "limit": given})
    assert svc.calls[0][1]["limit"] == sent


def test_neighbors_keeps_at_most_limit_rows(svc):
    svc.answer = [{"rel": "R", "node": {"id": str(n)}} for n in range(300)]
    ok, out = run("graph_neighbors", {"label": "Issue", "id": "i1"})
    assert ok and out["count"] == 50 and "cut" not in out


def test_neighbors_wants_a_node_type_and_an_id(svc):
    for label in ("", "Issue) DETACH DELETE (n", "Issue:User", "1Issue", None, "x" * 80):
        ok, out = run("graph_neighbors", {"label": label, "id": "i1"})
        assert not ok and "label must be one node type" in out["error"] and out["code"] == -32602
    for args in ({"label": "Issue"}, {"label": "Issue", "id": "  "}):
        ok, out = run("graph_neighbors", args)
        assert not ok and "id is empty" in out["error"]
    assert svc.calls == [], "nothing bad reaches context-svc"


# ---------- cut at 12,000 characters ----------
def test_a_large_search_result_is_cut_with_a_clear_marker(svc):
    svc.answer = {"items": [{"kind": "Document", "id": f"d{n}", "title": f"Doc {n}", "text": f"{n}" + "y" * 1900}
                            for n in range(10)]}  # fmt: skip
    ok, out = run("knowledge_search", {"query": "x"})
    assert ok and size(out) <= context_tools.MAX_CHARS == 12_000
    assert 0 < out["count"] < 10 and out["count"] == len(out["items"])
    assert [r["id"] for r in out["items"]] == [f"d{n}" for n in range(out["count"])], "the best results stay"
    assert out["cut"].startswith("(cut)") and f"showing {out['count']} of 10" in out["cut"]
    assert "12000 characters" in out["cut"]


def test_a_large_neighbors_result_is_cut(svc):
    svc.answer = [{"rel": "COMMENT_ON", "out": False, "label": "Comment",
                   "node": {"id": f"c{n}", "title": "t" * 600}} for n in range(50)]  # fmt: skip
    ok, out = run("graph_neighbors", {"label": "Issue", "id": "i1"})
    assert ok and size(out) <= 12_000 and out["cut"].startswith("(cut)")
    assert 0 < out["count"] < 50 and len(out["neighbors"]) == out["count"]


def test_a_small_result_has_no_marker(svc):
    svc.answer = {"items": [{"kind": "Issue", "id": "i1", "title": "Login"}]}
    ok, out = run("knowledge_search", {"query": "x"})
    assert ok and "cut" not in out and "(cut)" not in json.dumps(out)


def test_one_long_text_is_cut_inside_its_result(svc):
    svc.answer = {"items": [{"kind": "Document", "id": "d1", "text": "z" * 50_000},
                            {"kind": "Issue", "id": "i1", "title": "Login"}]}  # fmt: skip
    ok, out = run("knowledge_search", {"query": "x"})
    assert ok and out["count"] == 2 and "cut" not in out, "both results fit once the long text is cut"
    assert out["items"][0]["text"].endswith("… (cut)") and len(out["items"][0]["text"]) < 2_100
    assert size(out) <= 12_000


def test_a_result_too_large_alone_still_fits(svc):
    files = [{"id": f"a{n}", "filename": "f" * 150} for n in range(200)]
    huge = {"kind": "Document", "id": "d1", "attachments": files}
    svc.answer = {"items": [huge, {"kind": "Issue", "id": "i1"}]}
    ok, out = run("knowledge_search", {"query": "x"})
    assert ok and size(out) <= 12_000
    assert out["items"] == [] and out["count"] == 0 and out["cut"].startswith("(cut)")
    assert out["text"].endswith("(cut)") and '"id": "d1"' in out["text"]


def test_non_ascii_text_counts_as_the_model_gets_it(svc):
    svc.answer = {"items": [{"kind": "Issue", "id": f"i{n}", "text": "монгол хэл " * 150} for n in range(10)]}
    ok, out = run("knowledge_search", {"query": "x"})
    assert ok and size(out) <= 12_000 and out["cut"].startswith("(cut)")


def test_fit_is_exact_at_the_border():
    rows = [{"id": "a" * 40} for _ in range(5)]
    whole = context_tools.fit("items", rows)
    assert whole == {"items": rows, "count": 5}
    assert context_tools.fit("items", rows, limit=size(whole)) == whole
    less = context_tools.fit("items", rows, limit=size(whole) - 1)
    assert size(less) <= size(whole) - 1 and less["cut"].startswith("(cut)")


# ---------- errors: a readable tool error, never a crash ----------
def test_method_not_found_is_a_readable_tool_error(svc):
    """An older context-svc that does not have the two methods yet."""
    for name, args, method in (("knowledge_search", {"query": "x"}, "context.search"),
                               ("graph_neighbors", {"label": "Issue", "id": "i1"}, "context.neighbors")):  # fmt: skip
        svc.answer = RpcError(METHOD_NOT_FOUND, f"Method not found: {method}")
        ok, out = run(name, args)
        assert not ok and out["code"] == METHOD_NOT_FOUND
        assert "is not available" in out["error"] and "Go on without it" in out["error"]
        assert "Method not found" not in out["error"]


def test_a_cedar_denial_says_why(svc):
    svc.answer = RpcError(FORBIDDEN, "Cedar denies tool.context_read on this workspace")
    ok, out = run("knowledge_search", {"query": "x"})
    assert not ok and out == {"error": "knowledge search is not allowed: Cedar denies tool.context_read on this "
                                       "workspace", "code": FORBIDDEN}  # fmt: skip


def test_a_context_svc_error_is_short_and_readable(svc):
    svc.answer = RpcError(-32603, "Neo4j said: " + "boom " * 500)
    ok, out = run("graph_neighbors", {"label": "Issue", "id": "i1"})
    assert not ok and out["code"] == -32603 and out["error"].startswith("graph neighbors failed: Neo4j said")
    assert len(out["error"]) < 400


@pytest.mark.parametrize("error", [httpx.ConnectError("refused"), httpx.ReadTimeout("slow"), TimeoutError(),
                                   ValueError("not JSON"), KeyError("result")])  # fmt: skip
def test_context_svc_down_is_a_tool_error_not_a_crash(svc, error):
    svc.answer = error
    c = ctx()
    ok, out = run("knowledge_search", {"query": "x"}, c)
    assert not ok and out == {"error": "knowledge search is not reachable right now. Go on without it",
                              "code": -32013}  # fmt: skip
    ok, out = run("graph_neighbors", {"label": "Issue", "id": "i1"}, c)
    assert not ok and "graph neighbors is not reachable right now" in out["error"]
    assert c.calls == 2, "failed calls count against the harness limit like any other"


def test_over_the_limit_nothing_is_asked(svc):
    c = ctx(max_calls=1)
    assert run("knowledge_search", {"query": "x"}, c)[0]
    ok, out = run("knowledge_search", {"query": "y"}, c)
    assert not ok and tools.is_limit(out) and len(svc.calls) == 1
