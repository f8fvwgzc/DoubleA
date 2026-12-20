"""Steering task groups through the API (R91): pause, cancel, review, messages, more tasks, lists."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

from .conftest import ADMIN, rows, task
from .test_tasks import base, by_key, gate, refused, runs, states, until_states
from .test_tasks_events import all_events, frames


def steer(service, ns: str, group: dict, action: str, want: int = 200) -> dict:
    return service.call("POST", f"{base(ns, group)}/control", {"action": action}, want)


# ---- pause, resume, cancel ----
def test_a_paused_group_starts_nothing_until_it_is_resumed(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(
        ns, [task("first", f"{hold}\nANSWER: ran on"), task("next", "ANSWER: x", depends_on=["first"])]
    )
    until_states(service, ns, g, first="running")
    assert steer(service, ns, g, "resume")["status"] == "running"  # nothing to do
    assert steer(service, ns, g, "pause")["status"] == "paused"
    assert steer(service, ns, g, "pause")["status"] == "paused"
    flag.touch()
    seen = until_states(service, ns, g, first="succeeded", next="ready")  # the running task went on
    assert by_key(seen)["first"]["output"].strip() == "ran on"
    service.call("POST", f"{base(ns, g)}/tasks", {"tasks": [task("more", "ANSWER: x")]}, 201)
    seen = until_states(service, ns, g, more="ready")  # the scheduler looked at it, and started neither
    assert seen["status"] == "paused" and states(seen)["next"] == "ready" and len(runs(service, ns, g)) == 1
    assert steer(service, ns, g, "resume")["status"] == "running"
    done = service.ended(ns, g)
    assert done["status"] == "succeeded" and done["counts"] == {"succeeded": 3}
    for action in ("pause", "resume", "cancel"):
        e = refused(service, "POST", f"{base(ns, g)}/control", {"action": action}, 409, "conflict")
        assert e["message"] == "the task group is succeeded"
    refused(service, "POST", f"{base(ns, g)}/control", {"action": "stop"}, 422, "invalid_request")


def test_cancel_stops_running_tasks_and_ends_the_waiting_ones(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("done", "ANSWER: x"), task("long", "SLEEP: 60"),
                           task("asks", "APPROVE: rm -rf build"),
                           task("look", "ANSWER: x", review="person"),
                           task("next", "ANSWER: x", depends_on=["long"])])  # fmt: skip
    until_states(service, ns, g, done="succeeded", long="running", look="in_review")
    service.until(
        lambda: service.call("GET", base(ns, g)), lambda x: by_key(x)["asks"]["run_status"] == "waiting"
    )
    assert steer(service, ns, g, "cancel")["status"] in ("canceling", "canceled")
    end = service.until(lambda: service.call("GET", base(ns, g)), lambda x: x["status"] == "canceled")
    assert end["counts"] == {"succeeded": 1, "canceled": 4} and end["finished_at"]
    assert by_key(end)["next"]["error"] == "the task group was canceled"
    assert {r["task"]: r["status"] for r in runs(service, ns, g)} == {
        "done": "succeeded", "long": "canceled", "asks": "canceled", "look": "succeeded"}  # fmt: skip
    # nothing brings it back
    more = {"tasks": [task("more", "ANSWER: x")]}
    for path, body in (("control", {"action": "resume"}), ("tasks", more), ("tasks/next/retry", {})):
        e = refused(service, "POST", f"{base(ns, g)}/{path}", body, 409, "conflict")
        assert "canceled" in e["message"]
    assert all_events(service, ns, g)[-1][1:] == (
        "group.finished",
        {"status": "canceled", "counts": end["counts"]},
    )


def test_cancel_one_task_skips_what_needs_it(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [
        task("long", "SLEEP: 60"), task("after-long", "ANSWER: x", depends_on=["long"]),
        task("free", "ANSWER: x"),
        task("waits", "ANSWER: x", depends_on=["long"], run_if="all_finished"),
        task("flaky", "FAIL", max_attempts=5),
        task("clean", "ANSWER: x", depends_on=["long", "flaky"], run_if="all_finished"),
    ], max_parallel=3)  # fmt: skip
    path = f"{base(ns, g)}/tasks"
    # flaky waits for its next try
    until_states(service, ns, g, long="running", free="succeeded", flaky="ready")
    assert service.call("POST", f"{path}/waits/cancel")["status"] == "canceled"
    t = service.call("POST", f"{path}/flaky/cancel")
    assert (t["status"], t["attempt"], t["error"]) == ("canceled", 1, "canceled by admin")
    service.call("POST", f"{path}/long/cancel")
    done = service.ended(ns, g)
    assert done["status"] == "failed" and states(done) == {
        "long": "canceled", "after-long": "skipped", "free": "succeeded", "waits": "canceled",
        "flaky": "canceled", "clean": "succeeded"}  # fmt: skip
    assert by_key(done)["after-long"]["error"] == "prerequisite 'long' was canceled"
    for key in ("long", "free", "after-long"):
        refused(service, "POST", f"{path}/{key}/cancel", None, 409, "conflict")
    refused(service, "POST", f"{path}/ghost/cancel", None, 404, "not_found")


# ---- a person in the loop ----
def test_review_sends_back_until_it_is_okay(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("draft", "RUN: echo v1 > d.txt; cat d.txt", review="person"),
                           task("use", "RUN: cat d.txt", depends_on=["draft"])])  # fmt: skip
    path = f"{base(ns, g)}/tasks/draft/review"
    seen = service.ended(ns, g)  # it also comes back for a review
    assert seen["status"] == "running" and states(seen) == {"draft": "in_review", "use": "pending"}
    assert by_key(seen)["draft"]["output"] == "v1"
    refused(service, "POST", path, {"decision": "rework", "feedback": " "}, 422, "invalid_request")
    for n in (2, 3):
        t = service.call(
            "POST", path, {"decision": "rework", "feedback": f"RUN: echo v{n} >> d.txt; cat d.txt"}
        )
        assert t["status"] in ("ready", "running") and "echo v" in t["feedback"]
        seen = service.until(lambda: service.ended(ns, g), lambda x, n=n: by_key(x)["draft"]["attempt"] == n)
        t = by_key(seen)["draft"]
        assert (t["status"], t["failures"], t["output"].split()) == (
            "in_review",
            0,
            [f"v{i}" for i in range(1, n + 1)],
        )
        assert t["result"]["thread"]["resumed"] is True  # the same Codex session
    assert service.call("POST", path, {"decision": "approve", "user": "ann"})["status"] == "succeeded"
    done = service.ended(ns, g)
    assert done["status"] == "succeeded" and by_key(done)["use"]["output"].split() == ["v1", "v2", "v3"]
    e = refused(service, "POST", path, {"decision": "approve"}, 409, "conflict")
    assert e["message"] == "task 'draft' is succeeded, not in_review"
    said = [d["decision"] for _, kind, d in all_events(service, ns, g) if kind == "task.reviewed"]
    assert said == ["rework", "rework", "approve"]


def test_a_rejected_task_failed_and_can_be_canceled_in_review(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("one", "ANSWER: x", review="person"),
                           task("two", "ANSWER: x", review="person"),
                           task("after-one", "ANSWER: x", depends_on=["one"]),
                           task("after-two", "ANSWER: x", depends_on=["two"])])  # fmt: skip
    until_states(service, ns, g, one="in_review", two="in_review")
    t = service.call(
        "POST", f"{base(ns, g)}/tasks/one/review", {"decision": "reject", "feedback": "wrong customer"}
    )
    assert (t["status"], t["error"]) == ("failed", "wrong customer")
    assert service.call("POST", f"{base(ns, g)}/tasks/two/cancel")["status"] == "canceled"
    done = service.ended(ns, g)
    assert done["status"] == "failed"
    assert states(done) == {
        "one": "failed",
        "two": "canceled",
        "after-one": "skipped",
        "after-two": "skipped",
    }


def test_a_message_reaches_a_running_task_only(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    on = service.tmp / f"on-{uuid.uuid4().hex[:8]}"
    g = service.group(
        ns, [task("talk", f"RUN: touch {on}\n{hold}"), task("later", "ANSWER: x", depends_on=["talk"])]
    )
    path = f"{base(ns, g)}/tasks"
    service.until(on.exists, bool)
    e = refused(service, "POST", f"{path}/later/message", {"text": "hi"}, 409, "conflict")
    assert "is pending" in e["message"]
    refused(service, "POST", f"{path}/talk/message", {"text": ""}, 422, "invalid_request")
    t = service.call("POST", f"{path}/talk/message", {"text": "use the blue one", "user": "ann"})
    events = f"/namespaces/{ns}/runs/{t['run_id']}/events"
    with httpx.stream("GET", f"{service.base}/v1{events}", headers={"x-api-key": ADMIN}, timeout=30) as r:
        said = next(d for _, kind, d in frames(r.iter_lines()) if kind == "user.message")
    assert said == {"text": "use the blue one", "by": "ann"}
    flag.touch()
    done = service.ended(ns, g)
    assert by_key(done)["talk"]["output"].endswith("use the blue one")
    refused(service, "POST", f"{path}/talk/message", {"text": "hi"}, 409, "conflict")


# ---- more tasks, the same call twice, lists ----
def test_tasks_are_added_to_a_live_and_to_an_ended_group(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("aa", f"{hold}\nRUN: echo A > a.txt"), task("bad", "FAIL")])
    path = f"{base(ns, g)}/tasks"
    until_states(service, ns, g, aa="running", bad="failed")
    new = [
        task("cc", "RUN: cat a.txt b.txt", depends_on=["bb"]),
        task("bb", "RUN: echo B > b.txt", depends_on=["aa"]),
    ]
    live = service.call("POST", path, {"tasks": new}, 201)
    assert [t["key"] for t in live["tasks"]] == ["aa", "bad", "cc", "bb"]
    e = refused(service, "POST", path, {"tasks": [task("aa", "ANSWER: x")]}, 422, "invalid_request")
    assert "two tasks with the key 'aa'" in e["message"]
    refused(
        service, "POST", path, {"tasks": [task("dd", "ANSWER: x", depends_on=["zz"])]}, 422, "invalid_request"
    )
    flag.touch()
    done = service.ended(ns, g)
    assert done["status"] == "failed" and by_key(done)["cc"]["output"].split() == ["A", "B"]
    more = [task("dd", "RUN: cat a.txt", depends_on=["aa"]), task("ee", "ANSWER: x", depends_on=["bad"])]
    assert service.call("POST", path, {"tasks": more}, 201)["status"] == "running"
    done = service.ended(ns, g)
    tasks = by_key(done)
    assert (tasks["dd"]["output"], tasks["ee"]["status"]) == ("A", "skipped")
    assert {t["attempt"] for t in done["tasks"]} == {0, 1}  # the old ones did not run again


def test_the_same_idempotency_key_makes_one_group(service):
    ns = service.space()
    service.agent(ns)
    path, body = f"/namespaces/{ns}/task-groups", {"name": "Once", "tasks": [task("only", "ANSWER: x")]}
    key = {"Idempotency-Key": "order-7"}

    def post(_) -> tuple[int, str]:
        r = httpx.post(f"{service.base}/v1{path}", json=body, headers=key | {"x-api-key": ADMIN}, timeout=30)
        return r.status_code, r.json()["id"]

    with ThreadPoolExecutor(5) as pool:
        got = list(pool.map(post, range(5)))
    assert sorted(s for s, _ in got) == [200] * 4 + [201] and len({i for _, i in got}) == 1
    first = {"id": got[0][1]}
    service.ended(ns, first)
    assert service.call("POST", path, body, 200, headers=key)["status"] == "succeeded"  # also after its end
    e = refused(service, "POST", path, body | {"name": "Other"}, 409, "conflict", headers=key)
    assert "Idempotency-Key" in e["message"]
    made = service.call(
        "POST", "/clients", {"name": f"shop-{ns}", "scopes": ["run"], "namespaces": [ns]}, 201
    )
    mine = service.call(
        "POST", path, body, 201, headers=key, key=made["key"]
    )  # another client's key is its own
    assert mine["id"] != first["id"] and mine["client"] == f"shop-{ns}"
    assert len(service.call("GET", path)["items"]) == 2
    assert len(runs(service, ns, first)) == 1


def test_long_idempotency_keys_are_told_apart(service):
    ns = service.space()
    service.agent(ns)
    path, body = f"/namespaces/{ns}/task-groups", {"name": "Once", "tasks": [task("only", "ANSWER: x")]}
    for end in "ab":
        service.call("POST", path, body, 201, headers={"Idempotency-Key": "k" * 199 + end})


def test_groups_are_listed_newest_first_and_only_in_their_namespace(service):
    ns, other = service.space(), service.space()
    service.agent(ns)
    good = service.group(
        ns, [task("only", "ANSWER: x")], name="good", user="ann", metadata={"issue": "SHOP-1"}
    )
    bad = service.group(
        ns, [task("only", "FAIL"), task("next", "ANSWER: x", depends_on=["only"])], name="bad"
    )
    service.ended(ns, good), service.ended(ns, bad)
    live = service.group(ns, [task("only", "ANSWER: x", review="person")], name="live")
    service.ended(ns, live)

    def names(**params) -> list[str]:
        return [
            g["name"] for g in service.call("GET", f"/namespaces/{ns}/task-groups", params=params)["items"]
        ]

    assert names() == ["live", "bad", "good"]
    assert (names(status="succeeded"), names(status="failed"), names(status="running")) == (
        ["good"],
        ["bad"],
        ["live"],
    )
    assert (names(limit=1), names(limit=2, offset=1), names(offset=3)) == (["live"], ["bad", "good"], [])
    refused(
        service, "GET", f"/namespaces/{ns}/task-groups", None, 422, "invalid_request", params={"limit": 0}
    )
    rows = {g["name"]: g for g in service.call("GET", f"/namespaces/{ns}/task-groups")["items"]}
    assert rows["bad"]["counts"] == {"failed": 1, "skipped": 1} and rows["live"]["counts"] == {"in_review": 1}
    assert (rows["good"]["user"], rows["good"]["metadata"], rows["good"]["client"]) == (
        "ann",
        {"issue": "SHOP-1"},
        "admin",
    )
    assert service.call("GET", f"/namespaces/{other}/task-groups") == {"items": []}
    for path in ("", "/events", "/tasks/only"):
        refused(service, "GET", f"{base(other, good)}{path}", None, 404, "not_found")
    for path in ("tasks/only/review", "control", "tasks/only/cancel"):
        body = {"control": {"action": "cancel"}, "tasks/only/review": {"decision": "approve"}}.get(path)
        refused(service, "POST", f"{base(other, live)}/{path}", body, 404, "not_found")
    assert states(service.call("GET", base(ns, live))) == {"only": "in_review"}


def test_a_canceled_task_stops_a_run_whose_start_was_cut_off(service):
    """The run was made, then the process died before the scheduler wrote the task: the task still waits (R22)."""
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("hold", hold), task("later", "ANSWER: x", depends_on=["hold"])])
    first = until_states(service, ns, g, hold="running", later="pending")["tasks"][0]["run_id"]
    (made,) = rows(
        service, "SELECT id FROM oce.tasks WHERE group_id = $1 AND key = 'later'", uuid.UUID(g["id"])
    )
    run_id = uuid.uuid5(made["id"], "1")
    rows(service, """INSERT INTO oce.runs SELECT (jsonb_populate_record(r, jsonb_build_object(
           'id', $2::uuid, 'number', 9999, 'status', 'queued', 'started_at', NULL))).* FROM oce.runs r WHERE id = $1""",
         uuid.UUID(first), run_id)  # fmt: skip
    service.call("POST", f"{base(ns, g)}/tasks/later/cancel")
    done = until_states(service, ns, g, later="canceled")
    later = by_key(done)["later"]
    assert (later["run_id"], later["attempt"]) == (str(run_id), 1)
    run = service.call("GET", f"/namespaces/{ns}/runs/{run_id}")
    assert (run["status"], run["started_at"]) == ("canceled", None)
    flag.touch()
    assert states(service.ended(ns, g)) == {"hold": "succeeded", "later": "canceled"}
