"""The /mcp tool bridge for Codex (specs/agent-runs.md §3): MCP handshake, filtered tools, tool calls."""

import asyncio
import json
import uuid
from types import SimpleNamespace

from app.features import mcp, tools
from app.features.execute import LIVE


def live_run(rules: dict) -> str:
    rid = str(uuid.uuid4())
    tctx = tools.ToolCtx(uuid.UUID(rid), str(uuid.uuid4()), "coder", str(uuid.uuid4()), "tok", "code", {})
    # input={}: a code run, it never asks before actions
    LIVE[rid] = SimpleNamespace(tool_ctx=tctx, tools=tools.available(rules), input={})
    return rid


def one(rid: str, method: str, params: dict | None = None, mid: int | None = 1) -> dict | None:
    msg = {"jsonrpc": "2.0", "method": method, "params": params or {}} | (
        {"id": mid} if mid is not None else {}
    )
    return asyncio.run(mcp._one(msg, rid))


def test_handshake_echoes_the_protocol_version():
    rid = live_run({})
    r = one(rid, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}})
    assert r["result"]["protocolVersion"] == "2025-03-26"
    assert r["result"]["capabilities"] == {"tools": {"listChanged": False}}
    assert one(rid, "notifications/initialized", mid=None) is None, "notifications get no answer"


def test_tools_list_is_filtered_by_the_run_rules():
    rid = live_run({"tools_allow": ["context_read"], "actions": ["task.write"]})
    names = {t["name"] for t in one(rid, "tools/list")["result"]["tools"]}
    assert names == {"issues_get", "issues_list", "context_issue", "tasks_propose", "teams_list", "teams_get",
                     "projects_list", "tasks_list", "knowledge_search", "graph_neighbors"}  # fmt: skip
    assert all("inputSchema" in t for t in one(rid, "tools/list")["result"]["tools"])


def test_tools_call_returns_text_content_and_errors_as_results():
    rid = live_run({"actions": ["task.write"]})
    ok = one(rid, "tools/call", {"name": "tasks_propose", "arguments": {"tasks": [{"title": "Add tests"}]}})
    assert ok["result"]["isError"] is False
    assert json.loads(ok["result"]["content"][0]["text"])["proposed"] == 1
    denied = one(rid, "tools/call", {"name": "issues_comment", "arguments": {"issue_id": "x", "body": "hi"}})
    assert denied["result"]["isError"] is True and "not available" in denied["result"]["content"][0]["text"]
    assert one(rid, "resources/list")["error"]["code"] == -32601
