"""Schedules (R92): an agent works at set times, and people get its answer. The real service; time is moved in the
database."""

import json
import time
import uuid
from datetime import UTC, datetime, timedelta

from .conftest import free_port, rows, task
from .test_api_doc import SHOWN
from .test_proactive import SIGN, channel, chat, due, got, ns, read, schedule, until  # noqa: F401  (fixtures)
from .test_tasks_control import gate


def test_a_schedule_asks_the_agent_and_sends_its_answer(service, chat, ns):  # noqa: F811
    s = schedule(service, ns, user="kim@example.com", metadata={"issue": "ENG-12"}, remember=True)
    assert s["next_at"] > datetime.now(UTC).isoformat() and s["last"]["run_id"] is None
    due(service, ns)
    (msg,) = until(service, lambda: got(chat, ns), len)
    assert (msg["type"], msg["namespace"]) == ("message", ns)
    d = msg["data"]
    assert (d["text"], d["agent"], d["schedule"]) == ("Two invoices are late.", "helper", "daily")
    assert (d["user"], d["metadata"], d["conversation"]) == (
        "kim@example.com",
        {"issue": "ENG-12"},
        "schedule:daily",
    )
    s = read(service, ns, "schedules/daily")
    assert s["last"]["status"] == "succeeded" and s["running"] is None and s["next_at"] > s["last"]["at"]
    (run,) = read(service, ns, "runs", schedule="daily", metadata="issue=ENG-12")["items"]
    assert (run["id"], run["schedule"], run["client"]) == (d["run_id"], "daily", "admin")
    assert read(service, ns, "runs", metadata="issue=ENG-13")["items"] == []
    (sent,) = read(service, ns, "deliveries", status="sent")["items"]
    assert (set(sent), set(msg), set(d)) == (
        set(SHOWN["delivery"]),
        set(SHOWN["message"]),
        set(SHOWN["message"]["data"]),
    )
    assert (sent["id"], sent["attempts"], sent["error"]) == (msg["id"], 1, None)
    # the person answers in the same conversation
    r = service.call("POST", f"/namespaces/{ns}/agents/helper/ask", {
        "message": "SAY: Which ones?", "conversation": d["conversation"], "user": d["user"], "wait_s": 30})  # fmt: skip
    assert r["status"] == "succeeded"


def test_nothing_to_tell_is_not_told(service, chat, ns):  # noqa: F811
    schedule(service, ns, send="when_needed", message="SAY: NOTHING_TO_REPORT")
    due(service, ns)
    until(service, lambda: read(service, ns, "schedules/daily"), lambda s: s["last"]["status"] == "succeeded")
    schedule(service, ns, send="when_needed", message="SAY: Disk is full.")
    due(service, ns)
    (msg,) = until(service, lambda: got(chat, ns), len)
    assert msg["data"]["text"] == "Disk is full."


def test_missed_times_are_one_run(service, chat, ns):  # noqa: F811
    schedule(service, ns, every_s=60)
    due(service, ns, ago="3 days")
    until(service, lambda: got(chat, ns), len)
    time.sleep(1)
    assert len(got(chat, ns)) == 1 and len(read(service, ns, "runs")["items"]) == 1


def test_a_run_that_was_cut_off_is_found_again(service, chat, ns):  # noqa: F811
    """The start is made, then the service dies before the schedule knows it: no second run for that time."""
    schedule(service, ns)
    due(service, ns)
    until(service, lambda: got(chat, ns), len)
    run = read(service, ns, "runs")["items"][0]
    (row,) = rows(service, "SELECT s.id FROM oce.schedules s JOIN oce.spaces n ON n.id = s.space_id WHERE n.key = $1", ns)  # fmt: skip
    slot = datetime(2026, 12, 1, 9, tzinfo=UTC)
    rows(service, "UPDATE oce.runs SET id = $1 WHERE id = $2", uuid.uuid5(row["id"], slot.isoformat()), uuid.UUID(run["id"]))  # fmt: skip
    rows(service, "UPDATE oce.schedules SET next_at = $1, try_at = $1, last_run = NULL WHERE id = $2", slot, row["id"])  # fmt: skip
    assert len(until(service, lambda: got(chat, ns), lambda g: len(g) == 2)) == 2  # it is told, once
    assert len(read(service, ns, "runs")["items"]) == 1


def test_only_the_first_failure_in_a_row_is_told(service, chat, ns):  # noqa: F811
    schedule(service, ns, message="BROKE")
    for n in (1, 2):
        due(service, ns)
        s = until(service, lambda: read(service, ns, "schedules/daily"), lambda s, n=n: s["failures"] == n)
        assert s["last"]["status"] == "failed" and s["last"]["error"]
    time.sleep(1)
    (msg,) = got(chat, ns)
    assert msg["type"] == "schedule.failed" and msg["data"]["schedule"] == "daily"


def test_pause_resume_and_run_now(service, chat, ns):  # noqa: F811
    schedule(service, ns, enabled=False)
    path = f"/namespaces/{ns}/schedules/daily/control"
    assert read(service, ns, "schedules/daily")["next_at"] is None
    due(service, ns)
    s = service.call("POST", path, {"action": "run_now"})
    assert s["running"] == s["last"]["run_id"] and not s["enabled"]
    until(service, lambda: got(chat, ns), len)
    s = service.call("POST", path, {"action": "resume"})
    assert s["enabled"] and s["next_at"] > (datetime.now(UTC) + timedelta(minutes=50)).isoformat()
    assert service.call("POST", path, {"action": "pause"})["next_at"] is None
    time.sleep(1)
    assert len(got(chat, ns)) == 1


def test_once_and_then_never_again(service, chat, ns):  # noqa: F811
    soon = datetime.now(UTC) + timedelta(seconds=2)
    s = schedule(service, ns, every_s=None, at=soon.isoformat())
    assert s["next_at"] and s["every_s"] is None
    until(service, lambda: got(chat, ns), len)
    assert read(service, ns, "schedules/daily")["next_at"] is None
    e = schedule(service, ns, "late", 422, every_s=None, at="2020-01-01T00:00:00Z")["error"]
    assert e["message"] == "at: this time is over"


def test_the_authz_svc_is_asked_before_a_message(service, chat, ns):  # noqa: F811
    service.call(
        "PUT", f"/namespaces/{ns}/authz", {"url": f"{service.world}/authz/evaluation", "token": None}
    )
    line = "CALL: doublea_notify " + json.dumps({"channel": "own", "text": "forbidden words"})
    service.agent(ns, "helper", tools=["notify"])
    schedule(service, ns, message=line)
    r = service.call("POST", f"/namespaces/{ns}/agents/helper/ask", {"message": "SAY: hi", "wait_s": 30})
    assert r["status"] == "succeeded"
    due(service, ns)  # its question holds the word, so the start itself is refused
    s = until(service, lambda: read(service, ns, "schedules/daily"), lambda s: s["failures"] == 1)
    assert s["last"]["error"] == "not for this team"
    asked = [
        a["body"] for a in service.seen("authz") if a["body"]["subject"]["properties"]["namespace"] == ns
    ]
    assert asked[-1]["action"]["name"] == "run.start" and asked[-1]["context"]["schedule"] == "daily"


def test_a_message_to_a_live_run_is_asked_about_like_a_start(service, chat, ns):  # noqa: F811
    service.call(
        "PUT", f"/namespaces/{ns}/authz", {"url": f"{service.world}/authz/evaluation", "token": None}
    )
    service.agent(ns, "coder")
    flag, hold = gate(service)
    on = service.tmp / f"on-{ns}"
    g = service.group(ns, [task("talk", f"RUN: touch {on}\n{hold}")])
    path = f"/namespaces/{ns}/task-groups/{g['id']}/tasks/talk/message"
    service.until(on.exists, bool)
    e = service.call("POST", path, {"text": "say the forbidden word", "user": "ann"}, 403)["error"]
    assert (e["code"], e["message"]) == ("denied_by_authz", "not for this team")
    service.call("POST", path, {"text": "use blue", "user": "ann"})
    flag.touch()
    assert service.ended(ns, g)["tasks"][0]["output"].endswith("use blue")
    asked = [
        a["body"] for a in service.seen("authz") if a["body"]["subject"]["properties"]["namespace"] == ns
    ]
    said = [a["context"]["message"] for a in asked if a["context"].get("operation") == "message"]
    assert said == ["say the forbidden word", "use blue"]
    (row,) = [a for a in read(service, ns, "audit")["items"] if a["action"] == "run.message"]
    assert row["detail"] == {"user": "ann"}


def test_a_start_that_cannot_be_now_waits(service, chat, ns):  # noqa: F811
    """No answer from the authz-svc is no decision: the time is not lost."""
    service.call(
        "PUT", f"/namespaces/{ns}/authz", {"url": f"{service.world}/authz/evaluation", "token": None}
    )
    schedule(service, ns, message="broken")
    due(service, ns)
    s = until(service, lambda: read(service, ns, "schedules/daily"), lambda s: s["last"]["error"])
    assert "answered 500" in s["last"]["error"] and s["failures"] == 0 and s["next_at"] < datetime.now(UTC).isoformat()  # fmt: skip
    assert got(chat, ns) == []


def test_a_schedule_needs_the_right_to_ask(service, chat, ns):  # noqa: F811
    key = service.call("POST", "/clients", {"name": f"conf-{ns}", "scopes": ["configure"]}, 201)["key"]
    body = {"agent": "helper", "message": "Hi", "every_s": 60}
    e = service.call("PUT", f"/namespaces/{ns}/schedules/xx", body, 403, key)["error"]
    assert "scope 'run'" in e["message"]
    key = service.call("POST", "/clients", {"name": f"both-{ns}", "scopes": ["configure", "run"]}, 201)["key"]
    assert service.call("PUT", f"/namespaces/{ns}/schedules/xx", body, 200, key)["client"] == f"both-{ns}"


def test_an_agent_that_got_nothing_is_asked_again(service, chat, ns):  # noqa: F811
    """OpenClaw Enterprise restarts when the time comes: that is no failure, and nobody is told of one."""
    schedule(service, ns)
    service.stop()
    service.start(**chat.env | {"OCC_URL": f"http://127.0.0.1:{free_port()}"})
    try:
        due(service, ns)
        s = until(service, lambda: read(service, ns, "schedules/daily"), lambda s: s["last"]["error"])
        assert "not reachable" in s["last"]["error"] and s["failures"] == 0 and s["running"]
        first = s["last"]
    finally:
        service.stop()
        service.start(**chat.env)
    assert got(chat, ns) == []

    def tries() -> list[dict]:
        """Its next try is a minute later: not here. The agent may still be starting at the first of them."""
        rows(
            service,
            "UPDATE oce.runs SET finished_at = finished_at - interval '2 minutes' WHERE status = 'failed'",
        )
        return got(chat, ns)

    (msg,) = until(service, tries, len)
    s = read(service, ns, "schedules/daily")
    assert msg["type"] == "message" and msg["data"]["text"] == "Two invoices are late."
    assert (
        s["last"]["status"] == "succeeded" and s["last"]["run_id"] != first["run_id"] and s["failures"] == 0
    )
    assert s["last"]["at"] == first["at"], "the time it was due, not the time of the second try"


def test_a_time_that_is_over_does_not_come_back(service, chat, ns):  # noqa: F811
    """Pause and resume all schedules: one that was for a single time does not send its old answer again."""
    schedule(service, ns, every_s=None, at=(datetime.now(UTC) + timedelta(seconds=2)).isoformat())
    until(service, lambda: got(chat, ns), len)
    path = f"/namespaces/{ns}/schedules/daily/control"
    service.call("POST", path, {"action": "pause"})
    e = service.call("POST", path, {"action": "resume"}, 422)["error"]
    assert "this time is over" in e["message"]
    time.sleep(1)
    assert len(got(chat, ns)) == 1 and read(service, ns, "schedules/daily")["next_at"] is None


def test_a_slow_authz_svc_holds_up_only_its_own_namespace(service, chat, ns):  # noqa: F811
    other = service.space()
    service.agent(other, "helper", tools=["notify"])
    channel(service, other, "own", {"kind": "webhook", "url": f"{chat.url}/{other}", "secret": SIGN})
    service.call("PUT", f"/namespaces/{ns}/authz", {"url": f"{service.world}/authz/evaluation", "token": None, "timeout_s": 10, "on_error": "ask"})  # fmt: skip
    for i in range(4):
        schedule(service, ns, f"slow-{i}", message="slow")
        due(service, ns, f"slow-{i}")
    time.sleep(0.5)
    start = time.monotonic()
    schedule(service, other)
    due(service, other)
    until(service, lambda: got(chat, other), len)
    assert time.monotonic() - start < 8
    s = until(service, lambda: read(service, ns, "schedules/slow-0"), lambda s: s["last"]["error"])
    assert s["failures"] == 0 and s["next_at"], "no answer is no decision, also with on_error ask"
