"""OCC client (R88, R90, utils/occ.py): the envelope, errors per status, chat SSE, health, and no key in any
error or log; and what the fake OCC (tests/fake_occ.py) refuses like the real one. Runs against FakeOcc or a
one-off MockTransport: no network, no real OCC."""

import asyncio
import json
import logging
from types import SimpleNamespace as NS

import httpx
import pytest
from app.utils import occ

from .fake_occ import BILLING, KEY_REF, FakeOcc
from .fake_occ_chat import SLICE, error, reply, sse, text, tool_turn

PROVIDER_KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2
VALUES = {"models": {"providers": {"dw": {"api": "openai-responses", "apiKey": KEY_REF}}}}
RID = "req_123e4567-e89b-42d3-a456-426614174000"


@pytest.fixture(autouse=True)
def restore():
    yield
    occ.use_transport(None)


@pytest.fixture
def fake():
    return FakeOcc().install()


def answering(handler, **kw) -> None:
    """occ.client() over a one-off handler (request → httpx.Response)."""
    occ.use_transport(httpx.MockTransport(handler), **kw)


def envelope(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(
        status, json={"error": {"code": code, "message": message}, "meta": {"requestId": RID}}
    )


def failure(coro) -> occ.OccError:
    with pytest.raises(occ.OccError) as e:
        asyncio.run(coro)
    return e.value


async def failure_async(coro) -> occ.OccError:
    try:
        await coro
    except occ.OccError as e:
        return e
    raise AssertionError("no OccError")


async def collect(agent_id: str, body: dict | None = None) -> list[dict]:
    return [
        e
        async for e in occ.client().chat(agent_id, body or {"messages": [{"role": "user", "content": "hi"}]})
    ]


async def deployed(c: occ.Occ, fake: FakeOcc, deploy: bool = True) -> tuple[str, str]:
    """A ready Namespace with a Source, a Configuration and an Agent (deployed unless told not to)."""
    ns = (await c.post("/namespaces", {"name": "dw-test"}))["id"]
    await c.get(f"/namespaces/{ns}")
    source = {"name": "openai", "type": "static", "secret": PROVIDER_KEY}
    cs = (await c.post(f"/namespaces/{ns}/credential-sources", source))["id"]
    cfg = (await c.post(f"/namespaces/{ns}/configurations", {"kind": "agent", "values": VALUES}))["id"]
    auth = {"method": "credential_source", "sourceId": cs}
    agent = await c.post(f"/namespaces/{ns}/agents", {"name": "planner", "configurationId": cfg,
                         "executionMode": "embedded", "harnessAuth": auth,
                         "credentialSources": [{"sourceId": cs}]})  # fmt: skip
    if deploy:
        await c.post(f"/namespaces/{ns}/agents/{agent['id']}/deploy", {"development": True})
        fake.settle()
    return ns, agent["id"]


# ---- envelope and errors ----
def test_the_envelope_is_unwrapped_and_204_is_none(fake):
    async def go():
        c = occ.client()
        ns = await c.post("/namespaces", {"name": "dw-test"})
        assert ns["id"].startswith("ns_") and ns["status"] == "provisioning"
        assert (await c.get(f"/namespaces/{ns['id']}"))["status"] == "ready"
        cs = await c.post(f"/namespaces/{ns['id']}/credential-sources",
                          {"name": "openai", "type": "static", "secret": PROVIDER_KEY})  # fmt: skip
        assert (
            cs["id"].startswith("cs_")
            and "secret" not in json.dumps(cs)
            and PROVIDER_KEY not in json.dumps(cs)
        )
        assert await c.delete(f"/namespaces/{ns['id']}/credential-sources/{cs['id']}") is None

    asyncio.run(go())
    assert {r["headers"]["x-api-key"] for r in fake.requests} == {occ.TEST_KEY}
    assert all(r["query"] == "" for r in fake.requests)


@pytest.mark.parametrize("status", [401, 403, 404, 408, 409, 413, 501, 502, 503, 504])
def test_each_error_status_raises_with_code_message_and_request_id(status):
    answering(lambda r: envelope(status, f"CODE_{status}", f"message {status}"))
    e = failure(occ.client().get("/namespaces"))
    assert (e.status, e.code, e.message, e.request_id) == (status, f"CODE_{status}", f"message {status}", RID)
    assert str(e) == f"OCC {status} CODE_{status}: message {status}"
    assert not isinstance(e, occ.NotConnected)


def test_native_and_bare_errors_fall_back_to_their_text_or_the_status():
    answering(
        lambda r: httpx.Response(
            400, json={"error": {"message": "bad tool", "type": "invalid_request_error"}}
        )
    )
    e = failure(occ.client().get("/namespaces"))
    assert (e.status, e.code, e.message, e.request_id) == (400, "invalid_request_error", "bad tool", None)
    answering(lambda r: httpx.Response(409, json={"error": "taken"}))
    assert failure(occ.client().get("/namespaces")).message == "taken"
    answering(lambda r: httpx.Response(502, text="<html>proxy</html>"))
    e = failure(occ.client().get("/namespaces"))
    assert (e.code, e.message) == ("BAD_GATEWAY", "Bad Gateway")
    answering(lambda r: httpx.Response(200, text="<html>some other dev server on :3000</html>"))
    assert failure(occ.client().get("/namespaces")).code == "BAD_RESPONSE"


def test_a_connect_error_is_not_connected(fake):
    fake.down = True
    e = failure(occ.client().get("/namespaces"))
    assert isinstance(e, occ.NotConnected) and e.status == 0 and str(e) == occ.NOT_REACHABLE


def test_timeouts_and_lost_connections_are_errors_not_retries():
    calls = []

    def handler(r):
        calls.append(r)
        raise httpx.ReadTimeout("slow", request=r)

    answering(handler)
    assert failure(occ.client().post("/namespaces", {"name": "dw-x"})).status == 504
    assert len(calls) == 1, "never retried"


def test_not_configured_is_not_connected_and_sends_nothing(fake):
    for kw in ({"api_key": ""}, {"url": ""}):
        occ.use_transport(fake.transport(), **kw)
        e = failure(occ.client().get("/namespaces"))
        assert isinstance(e, occ.NotConnected) and e.message == occ.NOT_CONFIGURED
    assert fake.requests == []


def test_the_real_client_reads_the_settings_and_stays_off_when_non_agentic(monkeypatch):
    occ.use_transport(None)
    conf = NS(occ_url="", occ_api_key="", non_agentic=False)
    monkeypatch.setattr(occ, "settings", lambda: conf)
    assert occ.client().configured is False
    assert failure(occ.client().get("/installation")).message == occ.NOT_CONFIGURED
    conf.occ_url, conf.occ_api_key, conf.non_agentic = "http://127.0.0.1:9", "k" * 24, True
    occ.use_transport(None)
    assert occ.client().configured is True
    e = failure(occ.client().get("/installation"))
    assert isinstance(e, occ.NotConnected) and e.message == occ.OFF, "refused before any connection"
    assert asyncio.run(occ.client().health()) == {"ok": False, "error": occ.OFF}


def test_post_without_a_body_sends_none(fake):
    async def go():
        c = occ.client()
        ns, agent = await deployed(c, fake)
        assert (await c.post(f"/namespaces/{ns}/agents/{agent}/stop"))["desiredRuntimeState"] == "stopped"
        return await failure_async(c.post(f"/namespaces/{ns}/agents/{agent}/stop", {}))

    e = asyncio.run(go())
    assert (e.status, e.code) == (400, "INVALID_REQUEST"), "OCC refuses {} on stop"
    stop = fake.calls("POST", r".*/stop")[0]
    assert stop["json"] is None and "content-type" not in stop["headers"]


# ---- chat ----
def test_chat_yields_each_event_and_stops_at_done(fake):
    async def go():
        _, agent = await deployed(occ.client(), fake)
        fake.chat_scripts[agent] = [sse(reply("Hel", "lo")) + 'data: {"late": true}\n\n']
        return agent, await collect(agent, {"messages": [{"role": "user", "content": "hi"}], "stream": False})

    agent, events = asyncio.run(go())
    assert "".join(e["choices"][0]["delta"].get("content", "") for e in events) == "Hello"
    assert events[-1]["choices"][0]["finish_reason"] == "stop" and not any("late" in e for e in events)
    req = fake.calls("POST", r"/agents/.*/chat")[0]
    assert req["path"] == f"/agents/{agent}/chat" and req["query"] == ""
    assert req["json"]["stream"] is True and "model" not in req["json"], "stream forced on, no model field"
    assert not any(h.startswith("x-openclaw-") for h in req["headers"])


def test_chat_parses_sse_framing_and_tool_call_slices(fake):
    args = {"body": "x" * 600}
    raw = ': keepalive\r\n\r\ndata: {"choices": [{"index": 0,\r\ndata:  "delta": {"content": "a"}}]}\r\n\r\n'

    async def go():
        _, agent = await deployed(occ.client(), fake)
        fake.chat_scripts[agent] = [
            raw + "data: [DONE]\r\n\r\n",
            tool_turn(("comment_create", args, "call_1")),
        ]
        return await collect(agent), await collect(agent)

    framed, tools = asyncio.run(go())
    assert framed == [{"choices": [{"index": 0, "delta": {"content": "a"}}]}]
    calls = [c for e in tools for c in e["choices"][0]["delta"].get("tool_calls", [])]
    assert calls[0]["id"] == "call_1" and calls[0]["function"]["name"] == "comment_create"
    slices = [c["function"]["arguments"] for c in calls[1:]]
    assert all(len(s) <= SLICE for s in slices) and len(slices) == 3
    assert json.loads("".join(slices)) == args and tools[-1]["choices"][0]["finish_reason"] == "tool_calls"


def test_an_error_event_after_200_is_agent_error(fake):
    seen = []

    async def go():
        _, agent = await deployed(occ.client(), fake)
        fake.chat_scripts[agent] = [[*text("partial"), error(f"insufficient_quota for {PROVIDER_KEY}")]]
        async for e in occ.client().chat(agent, {"messages": []}):
            seen.append(e)

    e = failure(go())
    assert (e.status, e.code) == (200, "AGENT_ERROR") and "insufficient_quota" in e.message
    assert PROVIDER_KEY not in str(e) and len(seen) == 1


def test_a_stream_without_done_is_stream_cut(fake):
    seen = []

    async def go():
        _, agent = await deployed(occ.client(), fake)
        fake.chat_scripts[agent] = [sse(text("Hel"), done=False)]
        async for e in occ.client().chat(agent, {"messages": []}):
            seen.append(e)

    e = failure(go())
    assert (e.status, e.code, e.message) == (502, "STREAM_CUT", occ.STREAM_CUT) and len(seen) == 1


def test_chat_refusals_come_back_as_occ_errors(fake):
    async def go():
        c = occ.client()
        _, idle = await deployed(c, fake, deploy=False)
        out = [await failure_async(collect(idle))]  # never deployed → 503
        out.append(await failure_async(collect("agt_00000000-0000-4000-8000-000000000000")))
        fake.chat_scripts[idle] = []
        out.append(await failure_async(collect(idle, {"messages": [], "model": "gpt-5"})))
        out.append(await failure_async(collect(idle, {"messages": [], "user": "x" * 129})))
        out.append(await failure_async(collect("../namespaces")))
        return out

    got = [(e.status, e.code) for e in asyncio.run(go())]
    assert got == [(503, "DEPENDENCY_UNAVAILABLE"), (404, "NOT_FOUND"), (400, "INVALID_REQUEST"),
                   (400, "INVALID_REQUEST"), (400, "INVALID_REQUEST")]  # fmt: skip
    assert len(fake.calls("POST", r"/agents/.*/chat")) == 4, "a bad agent id is refused before sending"


def test_a_scripted_error_response_keeps_its_envelope(fake):
    async def go():
        _, agent = await deployed(occ.client(), fake)
        err = {"code": "BAD_GATEWAY", "message": "The Agent request was interrupted."}
        fake.chat_scripts[agent] = [(502, {"error": err, "meta": {"requestId": RID}})]
        return await failure_async(collect(agent))

    e = asyncio.run(go())
    assert (e.status, e.code, e.request_id) == (502, "BAD_GATEWAY", RID)


def test_the_fake_refuses_what_occ_refuses(fake):
    async def go():
        _, agent = await deployed(occ.client(), fake)
        async with httpx.AsyncClient(transport=fake.transport(), base_url=fake.url,
                                     headers={"x-api-key": fake.api_key}) as h:  # fmt: skip
            body = {"messages": [], "stream": True}
            routed = await h.post(f"/agents/{agent}/chat", json=body, headers={"x-openclaw-model": "x"})
            query = await h.post(f"/agents/{agent}/chat?model=x", json=body)
            listed = await h.get("/namespaces?limit=1")
        return routed.status_code, query.status_code, listed.status_code

    assert asyncio.run(go()) == (400, 400, 400)
    occ.use_transport(fake.transport(), api_key="occ-wrong-key-0000")
    assert failure(occ.client().get("/namespaces")).code == "UNAUTHENTICATED"


# ---- the fake's lifecycle (what the sync and the slots rely on) ----
def test_deploys_go_queued_running_succeeded_or_failed(fake):
    async def go():
        c = occ.client()
        ns, agent = await deployed(c, fake, deploy=False)
        rev = (await c.post(f"/namespaces/{ns}/agents/{agent}/deploy", {"development": True}))["id"]
        admitted = await c.get(f"/namespaces/{ns}/agents/{agent}")
        path = f"/namespaces/{ns}/agents/{agent}/deployments/{rev}"
        seen = [(await c.get(path))["status"] for _ in range(3)]
        live = await c.get(f"/namespaces/{ns}/agents/{agent}")
        fake.fail_next_deploy = BILLING
        bad = (await c.post(f"/namespaces/{ns}/agents/{agent}/deploy", {"development": True}))["id"]
        fake.settle()
        failed = await c.get(f"/namespaces/{ns}/agents/{agent}/deployments/{bad}")
        after = await c.get(f"/namespaces/{ns}/agents/{agent}")
        revisions = await c.get(f"/namespaces/{ns}/agents/{agent}/revisions")
        pod = set(fake.pods)
        stopped = await c.post(f"/namespaces/{ns}/agents/{agent}/stop")
        no_dev = await failure_async(c.post(f"/namespaces/{ns}/agents/{agent}/deploy", {}))
        return agent, rev, bad, admitted, seen, live, failed, after, revisions, pod, stopped, no_dev

    agent, rev, bad, admitted, seen, live, failed, after, revisions, pod, stopped, no_dev = asyncio.run(go())
    assert rev.startswith("rev_") and seen == ["queued", "running", "succeeded"]
    # OCC wants it running from the moment the deploy is accepted
    assert admitted["desiredRuntimeState"] == "running" and "activeRevisionId" not in admitted
    assert live["activeRevisionId"] == rev and live["desiredRuntimeState"] == "running"
    assert failed["status"] == "failed" and failed["error"]["code"] == "RUNTIME_MODEL_PROBE_FAILED"
    assert failed["error"]["data"]["runtimeFailure"]["cause"] == {"kind": "PROBE_STATUS", "detail": "billing"}
    # fake-desired-state-on-deploy: a failed redeploy leaves `running` and the revision before it
    assert (after["desiredRuntimeState"], after["activeRevisionId"]) == ("running", rev)
    assert [(r["id"], r["deploymentStatus"]) for r in revisions] == [(bad, "failed"), (rev, "succeeded")]
    assert revisions[0]["deploymentErrorCode"] == "RUNTIME_MODEL_PROBE_FAILED" and revisions[0]["createdAt"]
    assert pod == {agent}, "the failed deploy keeps its pod"
    assert stopped["desiredRuntimeState"] == "stopped" and "activeRevisionId" not in stopped
    assert fake.pods == set(), "until the stop"
    assert no_dev.status == 400, "embedded needs development: true"


def test_the_fake_takes_the_main_entry_only_and_never_renames_an_agent(fake):
    async def go():
        c = occ.client()
        ns, agent = await deployed(c, fake, deploy=False)
        base = f"/namespaces/{ns}/configurations"
        main = {"identity": {"name": "Planner"}, "description": "Plans the work."}
        ok = await c.post(
            base, {"kind": "agent", "values": {**VALUES, "agents": {"entries": {"main": main}}}}
        )
        out = []
        for entries in ({"main": main, "second": {}}, {"other": main}, {"main": {**main, "prompt": "x"}},
                        {"main": {"identity": {"name": "P", "emoji": "x"}}}):  # fmt: skip
            body = {"kind": "agent", "values": {**VALUES, "agents": {"entries": entries}}}
            out.append(await failure_async(c.post(base, body)))
        out.append(await failure_async(c.patch(f"/namespaces/{ns}/agents/{agent}", {"name": "renamed"})))
        source = {"name": "openai", "type": "static", "secret": PROVIDER_KEY}
        dup = await failure_async(c.post(f"/namespaces/{ns}/credential-sources", source))
        return ok, out, dup

    ok, out, dup = asyncio.run(go())
    assert ok["values"]["agents"]["entries"]["main"]["identity"] == {"name": "Planner"}
    assert [e.status for e in out] == [400] * 5 and dup.status == 409


def test_configurations_check_values_generations_and_references(fake):
    async def go():
        c = occ.client()
        ns, agent = await deployed(c, fake)
        base = f"/namespaces/{ns}/configurations"
        literal = {"models": {"providers": {"dw": {"apiKey": PROVIDER_KEY}}}}
        out = [await failure_async(c.post(base, {"kind": "agent", "values": literal}))]
        out.append(
            await failure_async(c.post(base, {"kind": "agent", "values": {**VALUES, "$include": "x.json5"}}))
        )
        cfg_id = fake.agents[agent]["configurationId"]
        patched = await c.patch(f"{base}/{cfg_id}", {"values": VALUES, "expectedGeneration": 1})
        out.append(
            await failure_async(c.patch(f"{base}/{cfg_id}", {"values": VALUES, "expectedGeneration": 1}))
        )
        out.append(await failure_async(c.delete(f"{base}/{cfg_id}")))
        cs = fake.agents[agent]["credentialSources"][0]["sourceId"]
        out.append(await failure_async(c.delete(f"/namespaces/{ns}/credential-sources/{cs}")))
        assert (await c.delete(f"/namespaces/{ns}/agents/{agent}"))["status"] == "deleting"
        fake.finish_delete(agent)  # OCC's teardown ended: until then both deletes below answer 409
        assert await c.delete(f"{base}/{cfg_id}") is None
        assert await c.delete(f"/namespaces/{ns}/credential-sources/{cs}") is None
        return patched, out

    patched, out = asyncio.run(go())
    assert patched["generation"] == 2
    assert [(e.status, e.code) for e in out] == [(400, "INVALID_REQUEST"), (400, "INVALID_REQUEST"),
                                                 (409, "RESOURCE_CONFLICT"), (409, "RESOURCE_CONFLICT"),
                                                 (409, "RESOURCE_CONFLICT")]  # fmt: skip
    assert PROVIDER_KEY not in out[0].message, "the refusal never echoes the value"


def test_namespaces_must_be_ready_and_names_are_checked(fake):
    async def go():
        c = occ.client()
        ns = (await c.post("/namespaces", {"name": "dw-new"}))["id"]
        early = await failure_async(
            c.post(f"/namespaces/{ns}/configurations", {"kind": "agent", "values": VALUES})
        )
        dup = await failure_async(c.post("/namespaces", {"name": "dw-new"}))
        bad = await failure_async(c.post("/namespaces", {"name": "DW_Bad"}))
        listed = await c.get("/namespaces")
        return early, dup, bad, listed

    early, dup, bad, listed = asyncio.run(go())
    assert (early.status, early.code) == (409, "NAMESPACE_NOT_READY")
    assert (dup.status, bad.status) == (409, 400)
    assert [(n["name"], n["status"]) for n in listed] == [("dw-new", "ready")]


def test_a_deleted_namespace_keeps_its_name_reserved(fake):
    async def go():
        c = occ.client()
        ns, agent = await deployed(c, fake)
        fake.delete_namespace(ns)
        gone = await failure_async(c.get(f"/namespaces/{ns}"))
        again = await failure_async(c.post("/namespaces", {"name": "dw-test"}))
        return gone, again, await c.get("/namespaces"), agent

    gone, again, listed, agent = asyncio.run(go())
    assert (gone.status, again.status, listed) == (404, 409, []), "taken for good, and not in the list"
    assert agent not in fake.agents and fake.pods == set() and fake.secrets == {}


# ---- health ----
def test_health(fake):
    assert asyncio.run(occ.client().health()) == {"ok": True, "installation_id": fake.installation_id}
    occ.use_transport(fake.transport(), api_key="occ-wrong-key-0000")
    assert asyncio.run(occ.client().health()) == {"ok": False, "error": occ.KEY_REFUSED}
    fake.install()
    fake.down = True
    assert asyncio.run(occ.client().health()) == {"ok": False, "error": "unreachable (make oce-up)"}
    occ.use_transport(fake.transport(), url="")
    assert asyncio.run(occ.client().health()) == {"ok": False, "error": "not configured"}
    answering(lambda r: httpx.Response(500, text="boom"))
    assert asyncio.run(occ.client().health()) == {"ok": False, "error": "HTTP 500"}
    answering(lambda r: httpx.Response(200, text="<html></html>"))
    assert asyncio.run(occ.client().health())["ok"] is False


def test_a_refused_or_missing_key_says_that_oce_svc_must_be_started_again():
    """oce-key-needs-restart: the settings are read once per process, so `make oce-key` alone never helps."""
    assert occ.KEY_REFUSED == "OCC_API_KEY refused (make oce-key, then stop and start oce-svc)"
    assert "make oce-key, then stop and start oce-svc" in occ.NOT_CONFIGURED


# ---- secrets ----
def test_chat_masks_the_model_key_the_caller_names(fake):
    """SEC-2: a key that is not `sk-` shaped, echoed by a provider, never reaches an error text."""
    model_key = "gsk_live_0123456789abcdefghij"

    async def go():
        _, agent = await deployed(occ.client(), fake)
        native = {"error": {"message": f"Invalid API Key {model_key}", "type": "invalid_request_error"}}
        fake.chat_scripts[agent] = [[error(f"upstream said: bad key {model_key}")], (401, native),
                                    [error(f"upstream said: bad key {model_key}")]]  # fmt: skip
        body = {"messages": [{"role": "user", "content": "hi"}]}

        async def turn(**kw):
            async for _ in occ.client().chat(agent, body, **kw):
                pass

        return [await failure_async(turn(secrets=(model_key, None))) for _ in range(2)], await failure_async(
            turn()
        )

    masked, unmasked = asyncio.run(go())
    assert [(e.status, e.code) for e in masked] == [(200, "AGENT_ERROR"), (401, "invalid_request_error")]
    for e in masked:
        assert model_key not in str(e) and model_key not in e.message and "[redacted]" in e.message
    assert model_key in unmasked.message, "without `secrets` the client cannot know this key"


def test_no_key_in_any_error_or_log(caplog):
    caplog.set_level(logging.DEBUG)
    occ_key, other_key = "occ-secret-service-key-abcdef0123456789", "azure-model-key-0123456789abcdef"
    stream = sse([text("a")[0], error(f"refused {occ_key} and {PROVIDER_KEY}")])

    def handler(r: httpx.Request) -> httpx.Response:
        if r.url.path.endswith("/chat"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=stream.encode())
        if r.url.path.endswith("/credential-sources"):
            return envelope(400, "INVALID_REQUEST", f"secret {other_key} rejected")
        if r.url.path == "/native":
            return httpx.Response(
                401, json={"error": {"message": f"Incorrect API key provided: {PROVIDER_KEY}"}}
            )
        return envelope(401, "UNAUTHENTICATED", f"key {occ_key} refused")

    answering(handler, api_key=occ_key)

    async def go():
        c, errors = occ.client(), []
        source = {"name": "o", "type": "static", "secret": other_key}
        calls = (c.get("/installation"), c.get("/native"), collect("agt_1"),
                 c.post("/namespaces/ns_1/credential-sources", source))  # fmt: skip
        for coro in calls:
            errors.append(await failure_async(coro))
        errors.append(await c.health())
        return errors

    errors = asyncio.run(go())
    texts = [str(e) for e in errors] + [repr(e) for e in errors] + [caplog.text, repr(occ.client())]
    texts += [e.message for e in errors if isinstance(e, occ.OccError)]
    for t in texts:
        assert occ_key not in t and PROVIDER_KEY not in t and other_key not in t, t
    assert "[redacted]" in errors[0].message and "[redacted]" in errors[3].message
    assert "OCC GET /installation → 401 UNAUTHENTICATED" in caplog.text, "errors are logged, without keys"
