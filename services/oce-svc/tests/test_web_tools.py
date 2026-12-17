"""web_search (R87): OpenAI's hosted search with the workspace's key, behind Cedar's `tool.web_search`."""

import asyncio
import json

import httpx
from app.features import tools, web_tools
from app.utils.models import ModelError, ModelUnavailable, Route

KEY = "sk-" + "z" * 40


def test_gated_by_cedar_tool_web_search():
    def names(rules):
        return {t.name for t in tools.available(rules)}

    assert "web_search" not in names({"tools_allow": ["context_read"]})
    assert "web_search" in names({"tools_allow": ["web_search"]})
    assert tools.BY_NAME["web_search"].mcp()["inputSchema"]["required"] == [
        "query"
    ], "Codex gets it on /mcp too"


def test_request_uses_hosted_search_with_sources():
    b = web_tools.request_body("gpt-x", "low", "latest python?", ["docs.python.org"])
    assert b["tools"] == [{"type": "web_search", "search_context_size": "medium",
                           "filters": {"allowed_domains": ["docs.python.org"]}}]  # fmt: skip
    assert b["include"] == ["web_search_call.action.sources"] and b["store"] is False
    assert b["reasoning"] == {"effort": "low"} and b["model"] == "gpt-x"
    assert "reasoning" not in web_tools.request_body("gpt-x", None, "q", [])
    assert web_tools._domains(["https://Docs.Python.org/3/", "bad domain", "-x.com", "a.io", "a.io"]) == [
        "docs.python.org", "a.io"]  # fmt: skip


def test_parse_answer_and_citations():
    data = {"output": [
        {"type": "web_search_call", "action": {"type": "search", "sources": [
            {"type": "url", "url": "https://a.io/x", "title": "A"}, {"type": "url", "url": "https://b.io"}]}},
        {"type": "message", "content": [{"type": "output_text", "text": "Python 3.15 is out (https://a.io/x).",
                                         "annotations": [{"type": "url_citation", "url": "https://a.io/x", "title": "A"},
                                                         {"type": "url_citation", "url": "javascript:alert(1)"}]}]},
    ]}  # fmt: skip
    out = web_tools.parse(data)
    assert out["answer"] == "Python 3.15 is out (https://a.io/x)." and out["searches"] == 1
    assert [s["url"] for s in out["sources"]] == [
        "https://a.io/x",
        "https://b.io",
    ], "cited first, no bad schemes"


def fake_http(monkeypatch, handler):
    seen = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    real = httpx.AsyncClient

    class Client(real):
        def __init__(self, **kw):
            super().__init__(transport=httpx.MockTransport(wrapped), **kw)

    monkeypatch.setattr(web_tools.httpx, "AsyncClient", Client)
    return seen


def route_to(monkeypatch, fail: Exception | None = None):
    async def route(ws, model, effort):
        if fail:
            raise fail
        return Route("gpt-x", "low", KEY, "https://api.openai.com/v1")

    monkeypatch.setattr(web_tools.models, "route", route)


def test_search_calls_the_workspace_endpoint(monkeypatch):
    route_to(monkeypatch)
    body = {
        "output": [{"type": "message", "content": [{"type": "output_text", "text": "ok", "annotations": []}]}]
    }
    seen = fake_http(monkeypatch, lambda r: httpx.Response(200, json=body))
    out = asyncio.run(web_tools._web_search(type("C", (), {"workspace_id": "ws"})(), {"query": " news "}))
    assert out == {"answer": "ok", "sources": [], "searches": 0}
    assert str(seen[0].url) == "https://api.openai.com/v1/responses"
    assert (
        seen[0].headers["Authorization"] == f"Bearer {KEY}" and json.loads(seen[0].content)["input"] == "news"
    )


def test_errors_are_short_and_never_hold_the_key(monkeypatch):
    route_to(monkeypatch)
    fake_http(monkeypatch, lambda r: httpx.Response(429, text=f"quota for {KEY}"))
    c = type("C", (), {"workspace_id": "ws"})()
    out = asyncio.run(web_tools._web_search(c, {"query": "x"}))
    assert out == {"error": "OpenAI rate limit or no credits left"} and KEY not in json.dumps(out)
    assert asyncio.run(web_tools._web_search(c, {"query": "  "})) == {"error": "query is empty"}
    route_to(monkeypatch, ModelError("OpenAI is not configured: configure OpenAI in Organization settings"))
    assert "configure OpenAI" in asyncio.run(web_tools._web_search(c, {"query": "x"}))["error"]
    route_to(monkeypatch, ModelUnavailable())
    assert asyncio.run(web_tools._web_search(c, {"query": "x"}))["error"]
