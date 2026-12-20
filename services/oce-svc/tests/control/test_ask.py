"""Ask an agent while OpenClaw Enterprise is not configured: what is refused, kept, queued
and told to the caller. test_ask_oce.py has the answers."""

import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from .conftest import OPENAI_KEY
from .test_authz import client
from .test_model_proxy import held


def frames(text: str) -> list[tuple[int, str, dict]]:
    """(id, event, data) of every server-sent event."""
    out = []
    for block in text.split("\n\n"):
        f = dict(line.split(": ", 1) for line in block.splitlines() if not line.startswith((":", "retry")))
        if f:
            out.append((int(f["id"]), f["event"], json.loads(f["data"])))
    return out


@pytest.fixture(scope="module")
def ns(service):
    ns = service.space()
    service.agent(ns)
    return ns


@pytest.fixture(scope="module")
def failed(service, ns) -> dict:
    """A run that ended: there is no OpenClaw Enterprise here."""
    body = {"message": "Hi", "user": "ann", "conversation": "c-1", "metadata": {"issue": "X-1"}, "wait_s": 30}
    return service.call("POST", f"/namespaces/{ns}/agents/coder/ask", body)


def test_a_wrong_request_makes_no_run(service):
    ns = service.space()
    service.agent(ns)
    path = f"/namespaces/{ns}/agents/coder/ask"
    for body, field in (
        ({}, "message"),
        ({"message": ""}, "message"),
        ({"message": "x", "stream": True}, "stream"),
        ({"message": "x", "conversation": "a b"}, "conversation"),
        ({"message": "x", "wait_s": 601}, "wait_s"),
        ({"message": "x", "wait_s": -1}, "wait_s"),
        ({"message": "x" * 200_001}, "message"),
        ({"message": "x", "user": "u" * 201}, "user"),
        ({"message": "x", "metadata": []}, "metadata"),
    ):
        e = service.call("POST", path, body, 422)["error"]
        assert e["code"] == "invalid_request" and e["details"][0]["field"] == field and field in e["message"]
    service.call("POST", path, {"message": "x"}, 422, headers={"Idempotency-Key": "k" * 201})
    assert service.call("POST", path, want=422, content=b"{", headers={"content-type": "application/json"})[
        "error"
    ]
    for where in (f"/namespaces/{ns}/agents/ghost/ask", "/namespaces/ghost/agents/coder/ask"):
        assert service.call("POST", where, {"message": "x"}, 404)["error"]["code"] == "not_found"
    assert service.call("GET", f"/namespaces/{ns}/runs") == {"items": []}


def test_only_a_key_that_may_run_here_can_ask(service, ns, failed):
    path, ask = f"/namespaces/{ns}/agents/coder/ask", {"message": "x"}
    (_, read), (_, configure) = client(service, "read"), client(service, "configure")
    for key in (read, configure):
        e = service.call("POST", path, ask, 403, key)["error"]
        assert e["code"] == "forbidden" and "'run'" in e["message"]
        assert service.call("GET", f"/namespaces/{ns}/runs/{failed['id']}", key=key)["id"] == failed["id"]
    body = {"name": f"else-{uuid.uuid4().hex[:8]}", "scopes": ["run"], "namespaces": ["another-team"]}
    other = service.call("POST", "/clients", body, 201)["key"]
    for method, where, sent in (("POST", path, ask), ("GET", f"/namespaces/{ns}/runs/{failed['id']}", None)):
        assert service.call(method, where, sent, 404, other)["error"]["code"] == "not_found"
    assert service.call("POST", path, ask, 401, "wrong")["error"]["code"] == "unauthorized"


def test_without_an_openai_key_nothing_starts(service):
    ns = f"team-{uuid.uuid4().hex[:8]}"
    service.call("POST", "/namespaces", {"key": ns}, 201)
    agent = f"/namespaces/{ns}/agents/coder"
    assert service.call("PUT", agent, {"name": "Coder"}, 409)["error"]["code"] == "openai_not_configured"
    service.call(
        "PUT", f"/namespaces/{ns}/openai", {"api_key": OPENAI_KEY, "base_url": f"{service.world}/v1"}
    )
    service.agent(ns)
    service.call("DELETE", f"/namespaces/{ns}/openai", want=204)
    assert (
        service.call("POST", f"{agent}/ask", {"message": "x"}, 409)["error"]["code"]
        == "openai_not_configured"
    )
    assert service.call("GET", f"/namespaces/{ns}/runs")["items"] == []


def test_without_openclaw_enterprise_the_run_says_why(service, ns, failed):
    assert failed["status"] == "failed" and failed["error"].startswith(
        "OpenClaw Enterprise is not configured"
    )
    assert (failed["agent"], failed["kind"], failed["output"], failed["approvals"]) == (
        "coder",
        "ask",
        "",
        [],
    )
    assert (failed["client"], failed["user"], failed["conversation"]) == ("admin", "ann", "c-1")
    assert (
        failed["metadata"] == {"issue": "X-1"}
        and failed["created_at"] <= failed["started_at"] <= failed["finished_at"]
    )
    oce = service.call("GET", f"/namespaces/{ns}/agents/coder")["oce"]
    assert (oce["synced"], oce["state"], oce["console_url"]) == (False, "absent", None)
    saved = service.call("PUT", f"/namespaces/{ns}/agents/other", {"name": "Other"})
    assert saved["key"] == "other" and "not configured" in saved["oce"]["reason"]


def test_runs_are_found_by_filter_and_only_in_their_namespace(service, ns, failed):
    path, rid = f"/namespaces/{ns}/runs", failed["id"]
    service.agent(ns, "quiet")
    assert service.call("GET", f"{path}/{rid}", params={"wait_s": 60}) == failed  # it ended: no wait
    assert rid in [
        r["id"] for r in service.call("GET", path, params={"status": "failed", "agent": "coder"})["items"]
    ]
    for none in (
        {"status": "succeeded"},
        {"agent": "quiet"},
        {"task_group": str(uuid.uuid4())},
        {"offset": 1000},
    ):
        assert service.call("GET", path, params=none)["items"] == [], none
    for wrong in ({"limit": 0}, {"limit": 201}, {"offset": -1}, {"task_group": "x"}):
        assert service.call("GET", path, want=422, params=wrong)["error"]["code"] == "invalid_request", wrong
    service.call("GET", f"{path}/{rid}", want=422, params={"wait_s": 601})
    service.call("GET", f"{path}/not-an-id", want=422)
    other = f"/namespaces/{service.space()}/runs"
    for method, where, body in (
        ("GET", "", None),
        ("GET", "/events", None),
        ("POST", "/control", {"action": "stop"}),
        ("POST", "/message", {"text": "x"}),
    ):
        for run in (f"{other}/{rid}", f"{path}/{uuid.uuid4()}"):
            assert service.call(method, run + where, body, 404)["error"]["code"] == "not_found", (method, run)


def test_an_ended_run_takes_no_more_orders(service, ns, failed):
    run = f"/namespaces/{ns}/runs/{failed['id']}"
    for where, body in (
        *(("control", {"action": a}) for a in ("stop", "pause", "resume")),
        ("message", {"text": "x"}),
    ):
        e = service.call("POST", f"{run}/{where}", body, 409)["error"]
        assert e["code"] == "conflict" and "failed" in e["message"]
    for where, body in (
        ("control", {"action": "explode"}),
        ("message", {"text": ""}),
        ("approvals/x", {"decision": "accept"}),
    ):
        assert service.call("POST", f"{run}/{where}", body, 422)["error"]["code"] == "invalid_request"
    gone = f"{run}/approvals/{uuid.uuid4()}"
    assert service.call("POST", gone, {"decision": "accept"}, 404)["error"]["code"] == "not_found"


def test_the_same_key_and_body_give_the_same_run(service, ns):
    path, body = f"/namespaces/{ns}/agents/coder/ask", {"message": "once", "user": "ann"}
    key = {"Idempotency-Key": uuid.uuid4().hex}
    first = service.call("POST", path, body | {"wait_s": 30}, headers=key)
    assert service.call("POST", path, body, headers=key) == first  # another wait_s is the same request
    for other in ({"message": "twice"}, {"user": "bob"}, {"conversation": "c"}, {"metadata": {"a": 1}}):
        e = service.call("POST", path, body | other, 409, headers=key)["error"]
        assert e["code"] == "conflict" and "Idempotency-Key" in e["message"], other
    e = service.call("POST", f"/namespaces/{ns}/agents/other/ask", body, None, headers=key)
    assert e["error"]["code"] in ("conflict", "not_found")
    _, mine = client(service, "run")
    assert (
        service.call("POST", path, body | {"wait_s": 30}, key=mine, headers=key)["id"] != first["id"]
    )  # per client
    assert service.call("POST", path, body | {"wait_s": 30})["id"] != first["id"]


def test_the_same_key_twice_at_once_gives_one_run(service, ns):
    def ask(n: int):
        return httpx.post(
            f"{service.base}/v1/namespaces/{ns}/agents/coder/ask",
            json={"message": "hurry"},
            timeout=60,
            headers={"Idempotency-Key": f"at-once-{n % 3}", "x-api-key": service.http.headers["x-api-key"]},
        )

    with ThreadPoolExecutor(12) as pool:
        got = list(pool.map(ask, range(36)))
    assert {r.status_code for r in got} <= {200, 202} and len({r.json()["id"] for r in got}) == 3


def test_a_run_waits_in_the_queue_and_can_be_stopped_there(service):
    ns = service.space(limits={"max_running_runs": 1})
    service.agent(ns)
    with held(service, ns):
        queued = service.call(
            "POST", f"/namespaces/{ns}/agents/coder/ask", {"message": "x", "wait_s": 1}, 202
        )
        assert queued["status"] == "queued" and queued["started_at"] is None
        run = f"/namespaces/{ns}/runs/{queued['id']}"
        for where, body in (("control", {"action": "pause"}), ("message", {"text": "x"})):
            assert service.call("POST", f"{run}/{where}", body, 409)["error"]["code"] == "conflict"
        done = service.call("POST", f"{run}/control", {"action": "stop", "user": "ann"})
        assert (done["status"], done["error"]) == ("canceled", "canceled before start") and done[
            "finished_at"
        ]
        got = frames(service.call("GET", f"{run}/events"))
        assert [e[1] for e in got] == ["run.queued", "run.finished"] and got[-1][2]["by"] == "ann"


def test_events_can_be_read_again_from_any_point(service, ns, failed):
    path = f"/namespaces/{ns}/runs/{failed['id']}/events"
    r = service.http.get(path)
    assert (
        r.headers["content-type"].startswith("text/event-stream") and r.headers["cache-control"] == "no-cache"
    )
    got = frames(r.text)
    assert [e[0] for e in got] == list(range(1, len(got) + 1)) and got[0][1] == "run.queued"
    assert (
        got[-1][1] == "run.finished"
        and got[-1][2]["status"] == "failed"
        and got[-1][2]["error"] == failed["error"]
    )
    assert frames(service.call("GET", path, params={"since": 1})) == got[1:]
    assert frames(service.call("GET", path, headers={"Last-Event-ID": "1"})) == got[1:]
    assert frames(service.call("GET", path, params={"since": -5})) == got
    service.call("GET", path, want=422, params={"since": "x"})
    for other in ("/v1/runs/{}/events", "/v1/namespaces/{}/events"):  # work-svc's own door does not open it
        r = httpx.get(
            service.base + other.format(failed["id"]),
            headers={"x-api-key": service.http.headers["x-api-key"]},
        )
        assert r.status_code in (403, 404)
