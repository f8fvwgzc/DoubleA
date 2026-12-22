"""How a message looks in each kind of channel, and which failures are tried again (R92, app/features/delivery.py)."""

import asyncio
import json
import subprocess
import sys

import httpx
import pytest
from app.control import timer
from app.control.schemas_proactive import ChannelIn, ScheduleIn
from app.features import delivery
from app.models import Schedule
from app.utils import egress
from app.utils.redact import text as redacted
from pydantic import ValidationError

HOOK = "https://hooks.slack.com/services/T0/B0/abcdefghijkl"
SPACE = "https://chat.googleapis.com/v1/spaces/AAA/messages?key=k-123456&token=t-123456"
SLACK = {"kind": "slack", "to": "C123", "link": None}


def event(type_: str = "message", **data) -> dict:
    data = {"agent": "helper", "name": "Helper", "text": "Hi", "metadata": {"issue": "ENG-12"}} | data
    return {"id": "e-1", "type": type_, "at": "2026-12-22T09:00:00Z", "namespace": "team-a", "data": data}


@pytest.fixture
def net(monkeypatch):
    """`net.answer` is what every address says; `net.got` what was sent."""

    class Net:
        got: list[httpx.Request] = []
        answer = httpx.Response(200, json={"ok": True})

        def __call__(self, r: httpx.Request) -> httpx.Response:
            self.got.append(r)
            if isinstance(self.answer, Exception):
                raise self.answer
            return self.answer

    n = Net()
    n.got = []
    monkeypatch.setattr(egress, "TRANSPORT", httpx.MockTransport(n))
    return n


def send(spec: dict, secret: str, ev: dict | None = None) -> None:
    asyncio.run(delivery.send(spec, secret, ev or event()))


def test_slack_by_bot_token(net):
    link = "https://app.example.com/i/{metadata.issue}"
    send(SLACK | {"link": link}, "xoxb-1", event(text="**Done**\n# Next\n<!channel> a & b"))
    r, body = net.got[0], json.loads(net.got[0].content)
    assert (
        str(r.url) == "https://slack.com/api/chat.postMessage"
        and r.headers["authorization"] == "Bearer xoxb-1"
    )
    assert body["channel"] == "C123"
    assert body["text"] == (
        "*Helper*\n*Done*\n*Next*\n&lt;!channel&gt; a &amp; b\n<https://app.example.com/i/ENG-12|Open>"
    )


def test_a_webhook_of_slack_and_of_google_chat(net):
    send(SLACK | {"to": None}, HOOK)
    send({"kind": "google_chat"}, SPACE, event(text="<users/all> " + "ü" * 5000))
    assert [str(r.url) for r in net.got] == [HOOK, SPACE]
    assert json.loads(net.got[0].content) == {"text": "*Helper*\nHi"}
    text = json.loads(net.got[1].content)["text"]
    assert "‹users/all›" in text and "<" not in text and text.endswith("…") and len(text.encode()) < 4000


def test_an_own_service_can_check_the_signature(net):
    send(
        {"kind": "webhook", "url": "https://shop.example.com/hook", "link": None},
        "s" * 32,
        event(text="Grüße"),
    )
    r = net.got[0]
    body = json.loads(r.content)
    assert body == event(text="Grüße") | {"link": None}
    assert r.headers["x-oce-delivery"] == "e-1" and r.headers["x-oce-event"] == "message"
    want = delivery.signature("s" * 32, r.headers["x-oce-timestamp"], r.content.decode())
    assert r.headers["x-oce-signature"] == want and want.startswith("v1=")


@pytest.mark.parametrize(
    ("answer", "later", "pause"),
    [
        (httpx.Response(200, json={"ok": False, "error": "channel_not_found"}), False, None),
        (httpx.Response(200, json={"ok": False, "error": "internal_error"}), True, None),
        (httpx.Response(200, text="<html>login"), False, None),
        (httpx.Response(200, json=["odd"]), False, None),
        (httpx.Response(429, headers={"retry-after": "30"}), True, 30),
        (httpx.Response(429, headers={"retry-after": "Wed"}), True, None),
        (httpx.Response(503), True, None),
        (httpx.Response(404), False, None),
        (httpx.Response(302, headers={"location": "http://169.254.169.254/"}), False, None),
        (httpx.ConnectError("no"), True, None),
    ],
)
def test_which_failures_are_tried_again(net, answer, later, pause):
    net.answer = answer
    with pytest.raises(delivery.NotSent) as e:
        send(SLACK, "xoxb-1")
    assert (e.value.later, e.value.pause_s) == (later, pause) and len(net.got) == 1


def test_a_link_needs_all_its_values_and_keeps_its_place():
    assert delivery.link("https://x.io/{namespace}/{metadata.issue}", event()) == "https://x.io/team-a/ENG-12"
    assert delivery.link("https://x.io/{metadata.other}", event()) is None
    odd = event(metadata={"issue": "../../a?b=<c>|d"})
    assert delivery.link("https://x.io/{metadata.issue}", odd) == "https://x.io/..%2F..%2Fa%3Fb%3D%3Cc%3E%7Cd"


@pytest.mark.parametrize(
    ("type_", "data", "head", "body"),
    [
        ("approval.needed", {"summary": "Run rm", "task": "api"}, "helper (task api) waits for your decision", "Run rm"),
        ("task.review_needed", {"name": "ENG-1", "task": "api", "output": "ok"}, "ENG-1: task api waits for your review", "ok"),
        ("task.finished", {"name": "ENG-1", "task": "api", "status": "failed", "error": "no"}, "ENG-1: task api failed", "no"),
        ("group.finished", {"name": "ENG-1", "status": "succeeded", "counts": {"succeeded": 4}}, "ENG-1 is done", "4 succeeded"),
        ("run.finished", {"status": "succeeded", "output": "42"}, "helper is done", "42"),
        ("schedule.failed", {"schedule": "daily", "error": "no key"}, "Schedule daily: helper could not do its work", "no key"),
    ],
)  # fmt: skip
def test_events_in_words(type_, data, head, body):
    assert delivery.words(event(type_, **data)) == (head, body)


@pytest.mark.parametrize(
    ("body", "says"),
    [
        ({"kind": "slack", "secret": "xoxb-123456789"}, "`to` is needed"),
        ({"kind": "slack", "secret": "xoxp-123456789", "to": "C1"}, "bot token xoxb-"),
        ({"kind": "google_chat", "secret": "not-a-url-at-all"}, "webhook URL"),
        ({"kind": "webhook", "secret": "s" * 32}, "url belongs to"),
        ({"kind": "slack", "secret": HOOK, "url": "https://x.example.com"}, "url belongs to"),
        ({"kind": "google_chat", "secret": SPACE, "to": "C1"}, "only for kind 'slack'"),
        ({"kind": "slack", "secret": HOOK, "link": "javascript:alert(1)"}, "pattern"),
        ({"kind": "slack", "secret": HOOK, "events": ["task.started"]}, "Input should be"),
    ],
)
def test_channels_that_cannot_work(body, says):
    with pytest.raises(ValidationError, match=says):
        ChannelIn.model_validate(body)


@pytest.mark.parametrize(
    ("more", "says"),
    [
        ({}, "exactly one of"),
        ({"cron": "0 9 * * *", "every_s": 60}, "exactly one of"),
        ({"cron": "0 9 31 2 *"}, "never happens"),
        ({"every_s": 5}, "greater than or equal to 60"),
        ({"at": "2027-01-31T09:00:00"}, "timezone"),
        ({"every_s": 60, "timezone": "Mars"}, "unknown"),
    ],
)
def test_schedules_that_cannot_work(more, says):
    with pytest.raises(ValidationError, match=says):
        ScheduleIn.model_validate({"agent": "helper", "message": "Look", **more})


@pytest.mark.parametrize(
    ("send_", "output", "want"),
    [
        ("when_needed", "NOTHING_TO_REPORT", None),
        ("when_needed", " **NOTHING_TO_REPORT**.\n", None),
        ("when_needed", "Invoice 42 is late.\nNOTHING_TO_REPORT", "Invoice 42 is late."),
        ("when_needed", "", None),
        ("always", "NOTHING_TO_REPORT", "NOTHING_TO_REPORT"),
    ],
)
def test_when_an_agent_has_nothing_to_tell(send_, output, want):
    assert timer.told(Schedule(key="daily", send=send_), output) == want


def test_no_log_holds_a_secret_of_a_channel():
    for secret in ("xoxb-12345-abcdefghij", "xapp-1-A1-22222222", HOOK, SPACE):
        assert secret not in redacted(f"failed for {secret}!") and "[redacted]" in redacted(secret)


def test_no_address_of_a_call_is_logged():
    """httpx logs every URL at INFO, and a webhook's address is its secret. In a process of its own: as it is started."""
    code = ("import asyncio, httpx, app.main\nfrom app.features import delivery\nfrom app.utils import egress\n"
            "egress.TRANSPORT = httpx.MockTransport(lambda r: httpx.Response(200, text='ok'))\n"
            f"asyncio.run(delivery.send({ {'kind': 'slack', 'to': None, 'link': None}!r}, {HOOK!r}, {event()!r}))\n"
            "app.main.log.info('sent')")  # fmt: skip
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "sent" in r.stderr, r.stderr
    assert "hooks.slack.com" not in r.stderr and "abcdefghijkl" not in r.stderr
