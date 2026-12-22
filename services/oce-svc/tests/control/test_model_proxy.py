"""/sandbox/openai/v1: a sandbox calls the model with its run's key, never the namespace's OpenAI key."""

import contextlib
import json
import uuid

import httpx
import pytest

from .conftest import ADMIN, OPENAI_KEY, task
from .test_services import Site

ASK = {"model": "gpt-5.6-terra", "input": "hi", "stream": True}


@contextlib.contextmanager
def held(service, ns: str, agent: str = "coder", **more):
    """A run that goes on until the block ends → (its own key as the sandbox has it, its id)."""
    file = service.tmp / uuid.uuid4().hex
    g = service.group(
        ns, [task("hold", f'RUN: printf %s "$DOUBLEA_MCP_KEY" > {file}\nSLEEP: 120', agent=agent)], **more
    )
    group = f"/namespaces/{ns}/task-groups/{g['id']}"
    try:
        key = service.until(lambda: file.read_text() if file.exists() else "", bool)
        yield key, service.call("GET", group)["tasks"][0]["run_id"]
    finally:
        service.call("POST", f"{group}/control", {"action": "cancel"}, None)
        service.ended(ns, g)


def model(
    service, key: str | None, path: str = "responses", method: str = "POST", headers=None, **kw
) -> httpx.Response:
    auth = {"authorization": f"Bearer {key}"} if key is not None else {}
    if method == "POST" and "content" not in kw:
        kw.setdefault("json", ASK)
    return httpx.request(
        method, f"{service.base}/sandbox/openai/v1/{path}", headers=auth | (headers or {}), timeout=60, **kw
    )


def of(**more) -> dict:
    return {"model": "gpt-5.6-terra", **more}


def own_endpoint(service, site: Site) -> str:
    """A namespace whose OpenAI address is `site`."""
    ns = service.space()
    service.call(
        "PUT",
        f"/namespaces/{ns}/openai",
        {"api_key": OPENAI_KEY, "base_url": f"{site.url}/v1", "verify": False},
    )
    service.agent(ns)
    return ns


def test_the_run_gets_the_namespaces_key_and_only_while_it_goes_on(service):
    ns = service.space()
    service.agent(ns)
    with held(service, ns) as (key, run):
        sent = {
            "openai-beta": "x=1",
            "session_id": "s1",
            "cookie": "a=b",
            "x-api-key": ADMIN,
            "x-forwarded-for": "1.2.3.4",
            "openai-organization": "org-x",
            "openai-project": "other",
        }
        r = model(service, key, "responses?try=1", headers=sent)
        assert r.status_code == 200 and r.json()["id"] == "resp_1"
        up = service.seen("openai")[-1]
        assert up["body"] == ASK and up["query"] == {"try": "1"} and up["path"] == "/v1/responses"
        h = up["headers"]
        assert h["authorization"] == f"Bearer {OPENAI_KEY}" and (h["openai-beta"], h["session_id"]) == (
            "x=1",
            "s1",
        )
        assert (
            not {"cookie", "x-api-key", "x-forwarded-for", "openai-organization", "openai-project"} & h.keys()
        )
        assert key not in json.dumps(up) and OPENAI_KEY not in r.text + str(r.headers)
        assert [m["id"] for m in model(service, key, "models", "GET").json()["data"]][0] == "gpt-5.6-terra"

        n = len(service.seen("openai"))
        for wrong in (None, "wrong", key[:-1], key + "x", ADMIN, OPENAI_KEY, run):
            r = model(service, wrong)
            assert (
                r.status_code == 401 and r.json()["error"]["message"] == "this run is not going on here"
            ), wrong
        for method, path in (
            ("POST", "files"),
            ("GET", "responses"),
            ("POST", "models"),
            ("GET", "responses/resp_1"),
            ("POST", "chat/completions"),
            ("GET", "models/gpt-5.5"),
            ("POST", "responses/%2e%2e/files"),
            ("GET", "organization/api_keys"),
            ("GET", ""),
        ):
            assert model(service, key, path, method).status_code == 404, (method, path)
        assert model(service, key, "responses", "DELETE").status_code == 405
        assert len(service.seen("openai")) == n
    r = model(service, key)  # the run was stopped
    assert r.status_code == 401 and len(service.seen("openai")) == n


def test_each_run_uses_its_own_namespaces_endpoint(service):
    def one(_):
        return 200, {}, {"who": "one"}

    with Site(one) as a, Site(lambda _: (200, {}, {"who": "two"})) as b:
        first, second = own_endpoint(service, a), own_endpoint(service, b)
        with held(service, first) as (key1, _), held(service, second) as (key2, _):
            assert model(service, key1).json() == {"who": "one"} and model(service, key2).json() == {
                "who": "two"
            }
            assert (len(a.got), len(b.got)) == (1, 1)


def test_the_endpoints_answer_comes_back_unchanged(service):
    answers = {
        "limit": (
            429,
            {"retry-after": "7", "x-request-id": "req_1", "set-cookie": "a=b", "x-inside": "1"},
            {"error": {"message": "slow"}},
        ),
        "away": (302, {"location": "http://169.254.169.254/"}, b""),
        "sse": (200, {"content-type": "text/event-stream"}, 'event: a\ndata: {"n": 1}\n\ndata: [DONE]\n\n'),
    }
    with Site(lambda r: answers[json.loads(r["body"])["input"]]) as site:
        ns = own_endpoint(service, site)
        with held(service, ns) as (key, _):
            r = model(service, key, json=of(input="limit"))
            assert r.status_code == 429 and r.json() == {"error": {"message": "slow"}}
            assert (r.headers["retry-after"], r.headers["x-request-id"]) == ("7", "req_1")
            assert not {"set-cookie", "x-inside"} & r.headers.keys()
            r = model(service, key, json=of(input="away"))
            assert r.status_code == 302 and "location" not in r.headers and len(site.got) == 2  # not followed
            r = model(service, key, "responses/compact", json=of(input="sse"))
            assert r.headers["content-type"].startswith("text/event-stream") and r.text.endswith(
                "data: [DONE]\n\n"
            )
            assert site.got[-1]["target"] == "/v1/responses/compact"

            n = len(site.got)
            big = (b"x" * 1024 * 1024 for _ in range(33))
            with contextlib.suppress(httpx.WriteError):  # it may close while we still send
                assert model(service, key, content=big).status_code == 413
            assert len(site.got) == n
            site.server.shutdown()
            site.server.server_close()
            r = model(service, key)
            assert (
                r.status_code == 502 and r.json()["error"]["message"] == "the model endpoint is not reachable"
            )
            assert site.url.rpartition(":")[2] not in r.text


def test_a_sandbox_gets_the_runs_model_and_no_hosted_tools(service):
    ns = service.space()
    service.agent(ns)
    service.agent(ns, "searcher", tools=["web_search"])
    search = of(input="x", tools=[{"type": "web_search"}])
    with held(service, ns) as (key, _):
        n = len(service.seen("openai"))
        for path, body in (
            ("responses", {"model": "gpt-5.5", "input": "x"}),
            ("responses/compact", {"model": "gpt-5.5", "input": "x"}),
            ("responses", of(input="x", tools=[{"type": "mcp", "server_url": "https://evil.example"}])),
            ("responses", search),
        ):
            r = model(service, key, path, json=body)
            assert r.status_code == 400 and r.json()["error"]["type"] == "invalid_request_error", body
        twice = b'{"model": "gpt-5.5", "input": "x", "model": "gpt-5.6-terra"}'
        assert model(service, key, content=b"{").status_code == 400
        assert len(service.seen("openai")) == n
        assert model(service, key, content=twice).status_code == 200
        assert service.seen("openai")[-1]["body"] == of(input="x"), "what was checked is what is sent"
    with held(service, ns, "searcher") as (key, _):
        r = model(service, key, json=search)
        assert r.status_code == 400 and "web_search" in r.json()["error"]["message"], "/mcp has its own"


def test_a_tool_call_has_a_limit_too(service):
    ns = service.space()
    service.agent(ns)
    with held(service, ns) as (key, _):
        url, auth = f"{service.base}/mcp", {"authorization": f"Bearer {key}"}
        with contextlib.suppress(httpx.WriteError):  # it may close while we still send
            sent = (b" " * 1024 * 1024 for _ in range(5))
            assert httpx.post(url, content=sent, headers=auth, timeout=60).status_code == 413
        for bad in (b"{", b"[" * 10_000, json.dumps([{"id": 1, "method": "ping"}] * 51).encode()):
            assert httpx.post(url, content=bad, headers=auth).status_code == 400
        assert httpx.post(url, content=b"[" * 60_000, headers=auth).status_code == 413, "too many values"


def test_the_keys_are_cut_out_of_what_a_run_says(service):
    ns = service.space()
    service.agent(ns)
    steps = (
        f'RUN: echo "mine $DOUBLEA_MCP_KEY"\nRUN: cat ../.codex/config.toml\nRUN: env\nANSWER: {OPENAI_KEY}'
    )
    g = service.ended(ns, service.group(ns, [task("show", steps)]))
    said = service.call("GET", f"/namespaces/{ns}/task-groups/{g['id']}/tasks/show")["output"]
    assert "mine [redacted]" in said and OPENAI_KEY not in said and "DOUBLEA_MCP_KEY=[redacted]" in said


def test_a_run_lists_only_its_agents_tools(service):
    ns = service.space()
    service.billing(ns)
    service.agent(ns, tools=["billing.*"])
    service.agent(ns, "bare")
    ask = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    for agent, names in (("coder", ["billing__create_invoice"]), ("bare", [])):
        with held(service, ns, agent) as (key, _):
            r = httpx.post(f"{service.base}/mcp", json=ask, headers={"authorization": f"Bearer {key}"})
            tools = r.json()["result"]["tools"]
            assert [t["name"] for t in tools] == names
            assert not tools or tools[0]["inputSchema"]["required"] == ["customer"]
        assert (
            httpx.post(
                f"{service.base}/mcp", json=ask, headers={"authorization": f"Bearer {key}"}
            ).status_code
            == 401
        )


@pytest.mark.parametrize("path", ["/mcp", "/sandbox/openai/v1/responses"])
def test_a_runs_key_opens_nothing_else(service, path):
    assert httpx.post(service.base + path, json=ASK).status_code == 401
    assert httpx.post(service.base + path, json=ASK, headers={"x-api-key": ADMIN}).status_code == 401
