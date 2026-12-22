"""Agents that reach people first (R92): channels, schedules, `notify` and events, on the real service."""

import json
import threading
import time
import uuid
from datetime import UTC, datetime

import httpx
import pytest
from app.features.delivery import signature
from app.utils import occ

from ..fake_occ import FakeOcc
from ..fake_occ_chat import reply
from .conftest import rows, task
from .test_ask_oce import Talk
from .test_services import Site

SIGN = "signing-secret-" + "0" * 20
refuse = threading.Event()


class Words(Talk):
    """`SAY: …` is the whole answer."""

    def turn(self, body: dict):
        for line in str(body["messages"][-1]["content"]).splitlines():
            if line.startswith("SAY: "):
                return reply(line[5:])
        return super().turn(body)


def chat_services(req: dict):
    """Slack, Google Chat and an own service. Everything fails while `refuse` is set."""
    if refuse.is_set():
        return 503, {"content-type": "text/plain"}, b"busy"
    if req["target"].startswith("/api/") and json.loads(req["body"])["channel"] == "C404":
        return 200, {"content-type": "application/json"}, b'{"ok": false, "error": "channel_not_found"}'
    return 200, {"content-type": "application/json"}, b'{"ok": true}'


@pytest.fixture(scope="module")
def chat(service):
    fake = FakeOcc()
    fake.deploy_steps, fake.chat_scripts = [], Words()

    def over_http(req: dict):
        r = fake.handle(httpx.Request(req["method"], fake.url + req["target"], headers=req["headers"], content=req["body"]))  # fmt: skip
        return r.status_code, {"content-type": r.headers.get("content-type", "application/json")}, r.content

    with Site(over_http) as site, Site(chat_services) as out:
        service.stop()
        env = {"OCC_URL": site.url, "OCC_API_KEY": occ.TEST_KEY, "OCE_MAX_RUNNING_AGENTS": "20",
               "SLACK_API_URL": f"{out.url}/api"}  # fmt: skip
        service.start(**env)
        out.env = env
        try:
            yield out
        finally:
            service.stop()
            service.start()


@pytest.fixture
def ns(service, chat):
    refuse.clear()
    ns = service.space()
    service.agent(ns, "helper", tools=["notify"])
    channel(service, ns, "own", {"kind": "webhook", "url": f"{chat.url}/{ns}", "secret": SIGN})
    return ns


def channel(service, ns: str, key: str, body: dict, want: int = 200) -> dict:
    return service.call("PUT", f"/namespaces/{ns}/channels/{key}", body, want)


def schedule(service, ns: str, key: str = "daily", want: int = 200, **more) -> dict:
    body = {
        "agent": "helper",
        "message": "SAY: Two invoices are late.",
        "channels": ["own"],
        "every_s": 3600,
    } | more
    return service.call("PUT", f"/namespaces/{ns}/schedules/{key}", body, want)


def due(service, ns: str, key: str = "daily", ago: str = "1 second") -> None:
    """Its time has come."""
    rows(service, f"""UPDATE oce.schedules SET next_at = now() - interval '{ago}', try_at = now() - interval '{ago}'
         WHERE key = $1 AND space_id = (SELECT id FROM oce.spaces WHERE key = $2)""", key, ns)  # fmt: skip


def got(chat, ns: str) -> list[dict]:
    """What the namespace's own service was sent."""
    return [json.loads(r["body"]) for r in chat.got if r["target"] == f"/{ns}"]


def until(service, read, ok):
    return service.until(read, ok, 30)


def read(service, ns: str, path: str, **params):
    return service.call("GET", f"/namespaces/{ns}/{path}", params=params)


def test_the_signature_is_over_what_was_sent(service, chat, ns):
    assert service.call("POST", f"/namespaces/{ns}/channels/own/test") == {"ok": True}
    r = next(r for r in chat.got if r["target"] == f"/{ns}")
    head, body = r["headers"], r["body"]
    assert head["x-oce-signature"] == signature(SIGN, head["x-oce-timestamp"], body)
    assert head["x-oce-event"] == "test" and json.loads(body)["id"] == head["x-oce-delivery"]


def test_an_agent_tells_people_by_itself(service, chat, ns):
    line = "CALL: doublea_notify " + json.dumps({"channel": "own", "text": "The disk is full: decide now."})
    r = service.call(
        "POST", f"/namespaces/{ns}/agents/helper/ask", {"message": line, "user": "ann", "wait_s": 30}
    )
    assert r["status"] == "succeeded" and "on its way" in r["output"]
    (msg,) = until(service, lambda: got(chat, ns), len)
    d = msg["data"]
    assert (d["text"], d["agent"], d["run_id"], d["user"]) == ("The disk is full: decide now.", "helper", r["id"], "ann")  # fmt: skip
    line = "CALL: doublea_notify " + json.dumps({"channel": "other", "text": "Hi"})
    r = service.call("POST", f"/namespaces/{ns}/agents/helper/ask", {"message": line, "wait_s": 30})
    assert "unknown channel" in r["output"]


def test_events_go_to_the_channels_that_want_them(service, chat, ns):
    hook = {"kind": "webhook", "url": f"{chat.url}/{ns}"}
    channel(service, ns, "own", hook | {"events": ["task.review_needed", "task.finished", "group.finished", "run.finished"]})  # fmt: skip
    channel(service, ns, "quiet", hook | {"secret": SIGN})
    service.agent(ns, "coder")
    g = service.group(ns, [task("api", "ANSWER: done", review="person"), task("docs", "ANSWER: ok", depends_on=["api"])],
                      name="ENG-12: refunds", metadata={"issue": "ENG-12"})  # fmt: skip
    (msg,) = until(service, lambda: got(chat, ns), len)
    assert msg["type"] == "task.review_needed" and msg["data"]["metadata"] == {"issue": "ENG-12"}
    assert (msg["data"]["name"], msg["data"]["task"], msg["data"]["task_group"]) == (
        "ENG-12: refunds",
        "api",
        g["id"],
    )
    service.call("POST", f"/namespaces/{ns}/task-groups/{g['id']}/tasks/api/review", {"decision": "approve"})
    all_ = until(service, lambda: got(chat, ns), lambda x: len(x) == 4)
    assert [m["type"] for m in all_] == [
        "task.review_needed",
        "task.finished",
        "task.finished",
        "group.finished",
    ]
    assert all_[-1]["data"]["counts"] == {"succeeded": 2}
    assert [x["id"] for x in read(service, ns, "task-groups", metadata="issue=ENG-12")["items"]] == [g["id"]]
    assert read(service, ns, "task-groups", metadata="issue=ENG-1")["items"] == []
    service.call("GET", f"/namespaces/{ns}/task-groups", want=422, params={"metadata": "issue"})
    service.call("POST", f"/namespaces/{ns}/agents/helper/ask", {"message": "SAY: 42", "wait_s": 30})
    all_ = until(service, lambda: got(chat, ns), lambda x: len(x) == 5)
    assert (all_[-1]["type"], all_[-1]["data"]["output"]) == ("run.finished", "42")


def test_a_person_hears_of_an_approval(service, chat, ns):
    service.call("PUT", f"/namespaces/{ns}/authz", {"url": f"{service.world}/authz/evaluation", "token": None, "actions": ["tool.call"]})  # fmt: skip
    channel(service, ns, "own", {"kind": "webhook", "url": f"{chat.url}/{ns}", "events": ["approval.needed"]})
    line = "CALL: doublea_notify " + json.dumps({"channel": "own", "text": "needs-person"})
    r = service.call("POST", f"/namespaces/{ns}/agents/helper/ask", {"message": line}, 202)
    (msg,) = until(service, lambda: got(chat, ns), len)
    d = msg["data"]
    assert (msg["type"], d["run_id"], d["kind"]) == ("approval.needed", r["id"], "tool")
    path = f"/namespaces/{ns}/runs/{r['id']}/approvals/{d['approval_id']}"
    service.call("POST", path, {"decision": "accept"})
    all_ = until(service, lambda: got(chat, ns), lambda x: len(x) == 2)
    assert all_[-1]["data"]["text"] == "needs-person"


def test_a_message_waits_until_its_channel_is_back(service, chat, ns):
    refuse.set()
    schedule(service, ns)
    due(service, ns)
    (d,) = until(service, lambda: read(service, ns, "deliveries", status="pending")["items"],
                 lambda x: x and x[0]["attempts"])  # fmt: skip
    assert d["error"] == "answered 503" and d["next_attempt_at"] > datetime.now(UTC).isoformat()
    refuse.clear()
    service.stop()  # it is stored: a restart loses nothing
    service.start(**chat.env)
    rows(service, "UPDATE oce.deliveries SET next_at = now() WHERE id = $1", uuid.UUID(d["id"]))
    msgs = until(service, lambda: got(chat, ns), lambda x: len(x) >= 2)
    assert {m["id"] for m in msgs} == {d["id"]}
    sent = until(
        service, lambda: read(service, ns, "deliveries")["items"][0], lambda x: x["status"] == "sent"
    )
    assert sent["attempts"] == 2


def test_slack_says_no(service, chat, ns):
    channel(service, ns, "slack", {"kind": "slack", "secret": "xoxb-1234567890", "to": "C404"})
    e = service.call("POST", f"/namespaces/{ns}/channels/slack/test", want=502)["error"]
    assert (e["code"], e["message"]) == ("channel_failed", "Slack: channel_not_found")
    schedule(service, ns, channels=["slack"])
    due(service, ns)
    (d,) = until(service, lambda: read(service, ns, "deliveries", status="failed")["items"], len)
    channel(service, ns, "slack", {"kind": "slack", "to": "C1"})  # the token is kept
    assert service.call("POST", f"/namespaces/{ns}/deliveries/{d['id']}/retry")["status"] == "pending"
    until(service, lambda: read(service, ns, "deliveries", status="sent")["items"], len)
    service.call("POST", f"/namespaces/{ns}/deliveries/{d['id']}/retry", want=409)
    said = [json.loads(r["body"]) for r in chat.got if r["target"] == "/api/chat.postMessage"][-1]
    assert (said["channel"], said["text"]) == ("C1", "*daily*\nTwo invoices are late.")


def test_a_secret_stays_where_it_belongs(service, chat, ns):
    c = read(service, ns, "channels/own")
    assert c["secret_set"] and SIGN not in json.dumps(c) and "address" not in c
    for body, says in (
        ({"kind": "webhook", "url": "http://127.0.0.1:1/x"}, "send the secret again"),
        ({"kind": "slack", "to": "C1"}, "needs the field secret"),
        ({"kind": "google_chat", "secret": "https://evil.example.com/v1/spaces/x"}, "chat.googleapis.com"),
        ({"kind": "webhook", "url": "http://10.0.0.1/x", "secret": SIGN}, "OCE_EGRESS_ALLOW_HOSTS"),
    ):
        e = channel(service, ns, "own", body, 422)["error"]
        assert says in e["message"], e
    assert channel(service, ns, "own", {"kind": "webhook", "url": f"{chat.url}/other"})["url"].endswith(
        "/other"
    )


def test_what_is_used_cannot_be_deleted_and_other_namespaces_see_nothing(service, chat, ns):
    schedule(service, ns)
    assert "daily" in service.call("DELETE", f"/namespaces/{ns}/channels/own", want=409)["error"]["message"]
    assert "daily" in service.call("DELETE", f"/namespaces/{ns}/agents/helper", want=409)["error"]["message"]
    other = service.space()
    for path in ("channels/own", "schedules/daily"):
        service.call("GET", f"/namespaces/{other}/{path}", want=404)
    assert read(service, other, "schedules")["items"] == read(service, other, "channels")["items"] == []
    service.call(
        "PUT", f"/namespaces/{other}/schedules/xx", {"agent": "helper", "message": "Hi", "every_s": 60}, 404
    )
    e = schedule(service, ns, "xx", 422, channels=["own", "nope"])["error"]
    assert e["details"] == {"channels": ["nope"]}
    service.call("DELETE", f"/namespaces/{ns}/schedules/daily", want=204)
    service.call("DELETE", f"/namespaces/{ns}/channels/own", want=204)
    service.call("DELETE", f"/namespaces/{ns}", want=204, params={"force": True})


def test_a_channel_that_is_down_rests_and_loses_nothing(service, chat, ns):
    """One call finds out; the others wait with it. A message that never works goes behind the others."""
    refuse.set()
    rows(service, """INSERT INTO oce.deliveries (id, space_id, channel, type, data, status, attempts, next_at)
        SELECT gen_random_uuid(), id, 'own', 'message', '{"text": "x"}', 'pending', 0, now()
        FROM oce.spaces, generate_series(1, 12) WHERE key = $1""", ns)  # fmt: skip
    until(service, lambda: got(chat, ns), len)
    time.sleep(3)
    assert len(got(chat, ns)) == 1
    items = read(service, ns, "deliveries", status="pending")["items"]
    assert sorted(d["attempts"] for d in items) == [0] * 11 + [1]
    tried = next(d["id"] for d in items if d["attempts"])
    refuse.clear()
    rows(service, "UPDATE oce.deliveries SET next_at = now() WHERE status = 'pending'")
    until(service, lambda: read(service, ns, "deliveries", status="sent")["items"], lambda d: len(d) == 12)
    assert [m["id"] for m in got(chat, ns)][-1] == tried
