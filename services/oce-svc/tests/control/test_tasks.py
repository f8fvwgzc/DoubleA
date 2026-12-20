"""The task scheduler through the API (R91): what starts when, the limits, what a failure does, retries."""

import uuid
from pathlib import Path

import pytest

from .conftest import Service, free_port, task


# ---- helpers, also for test_tasks_control.py and test_tasks_events.py ----
def gate(service) -> tuple[Path, str]:
    """A file, and the step that waits for it (20 s at most, so nothing stays behind)."""
    flag = service.tmp / f"gate-{uuid.uuid4().hex[:8]}"
    return flag, f"RUN: n=0; until [ -e {flag} ] || [ $n -gt 200 ]; do n=$((n+1)); sleep 0.1; done"


def base(ns: str, group: dict) -> str:
    return f"/namespaces/{ns}/task-groups/{group['id']}"


def refused(service, method: str, path: str, body, status: int, code: str, **kw) -> dict:
    got = service.call(method, path, body, status, **kw)["error"]
    assert got["code"] == code, got
    return got


def by_key(group: dict) -> dict[str, dict]:
    return {t["key"]: t for t in group["tasks"]}


def states(group: dict) -> dict[str, str]:
    return {t["key"]: t["status"] for t in group["tasks"]}


def until_states(service, ns: str, group: dict, **want: str) -> dict:
    """The group once these tasks have these statuses."""
    return service.until(
        lambda: service.call("GET", base(ns, group)), lambda g: want.items() <= states(g).items()
    )


def runs(service, ns: str, group: dict) -> list[dict]:
    return service.call("GET", f"/namespaces/{ns}/runs", params={"task_group": group["id"], "limit": 200})[
        "items"
    ]


def most_at_once(rows: list[dict]) -> int:
    steps = sorted([(r["started_at"], 1) for r in rows] + [(r["finished_at"], -1) for r in rows])
    now = most = 0
    for _, d in steps:
        now += d
        most = max(most, now)
    return most


@pytest.fixture(scope="module", autouse=True)
def retried(service):
    """Started first and read last: the scheduler waits 10 s before it tries a failed task again."""
    ns = service.space()
    service.agent(ns)
    # an `ask` task always fails here: no OpenClaw Enterprise is connected
    return ns, service.group(ns, [
        task("flaky", "RUN: echo one > work.txt\nFAIL", max_attempts=3),
        task("after", "RUN: cat work.txt", depends_on=["flaky"]),
        task("hopeless", "Say hi", kind="ask", max_attempts=2),
        task("never", "ANSWER: no", depends_on=["hopeless"])])  # fmt: skip


# ---- order and parallel runs ----
def test_parallel_runs_keep_to_the_limits_of_group_and_namespace(service):
    ns = service.space(limits={"max_parallel_tasks": 3})
    service.agent(ns)
    two = service.group(ns, [task(f"t{i}", "SLEEP: 0.5") for i in range(5)], max_parallel=2)
    assert service.ended(ns, two)["status"] == "succeeded"
    assert two["max_parallel"] == 2 and most_at_once(runs(service, ns, two)) == 2

    many = [
        service.group(ns, [task(f"t{i}", "SLEEP: 0.5") for i in range(3)], max_parallel=50) for _ in range(2)
    ]
    assert [service.ended(ns, g)["status"] for g in many] == ["succeeded"] * 2
    assert [g["max_parallel"] for g in many] == [3, 3]  # never above the namespace's own
    assert most_at_once([r for g in many for r in runs(service, ns, g)]) == 3


def test_a_wide_diamond_runs_every_task_once_after_its_prerequisites(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    count = service.tmp / "diamond"
    sides = [f"side{i}" for i in range(4)]
    g = service.group(ns, [  # given last to first
        task("join", f"RUN: echo join >> {count}; cat side*.txt", depends_on=[*sides, "top"]),
        *(task(s, f"RUN: echo {s} >> {count}; cat top.txt > {s}.txt", depends_on=["top"]) for s in sides),
        task("top", f"{hold}\nRUN: echo top >> {count}; echo T > top.txt")])  # fmt: skip
    seen = by_key(until_states(service, ns, g, top="running"))
    assert seen["join"]["waiting_for"] == [*sides, "top"] and seen["side0"]["waiting_for"] == ["top"]
    flag.touch()
    done = service.ended(ns, g)
    assert done["status"] == "succeeded" and done["counts"] == {"succeeded": 6}
    tasks = by_key(done)
    assert tasks["join"]["output"].split() == ["T"] * 4  # the work of every branch
    for t in done["tasks"]:
        assert t["attempt"] == 1 and t["waiting_for"] == []
        assert all(tasks[d]["finished_at"] <= t["started_at"] for d in t["depends_on"])
    assert sorted(count.read_text().split()) == sorted(tasks)


def test_higher_priority_starts_first(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("low", "ANSWER: x", priority=-5), task("mid", "ANSWER: x"),
                           task("mid2", "ANSWER: x"),
                           task("high", "ANSWER: x", priority=50)], max_parallel=1)  # fmt: skip
    done = service.ended(ns, g)
    assert [t["key"] for t in sorted(done["tasks"], key=lambda t: t["started_at"])] == [
        "high",
        "mid",
        "mid2",
        "low",
    ]
    assert [t["key"] for t in done["tasks"]] == ["low", "mid", "mid2", "high"]  # shown as they were given


def test_two_instances_never_run_a_task_twice(service):
    ns = service.space()
    service.agent(ns)
    count = service.tmp / "two-instances"
    other = Service(service.tmp, service.env, free_port(), service.world_port)
    other.start()
    try:
        groups = [
            service.group(ns, [task(f"g{n}t{i}", f"RUN: echo g{n}t{i} >> {count}") for i in range(4)])
            for n in range(2)
        ]
        long = service.group(ns, [task("long", "SLEEP: 60")])
        done = [other.ended(ns, g) for g in groups]
        until_states(other, ns, long, long="running")
        other.call("POST", f"{base(ns, long)}/control", {"action": "cancel"})  # whichever of them runs it
        assert service.ended(ns, long)["status"] == "canceled"
    finally:
        other.http.close()
        other.stop()
    assert [g["status"] for g in done] == ["succeeded"] * 2
    assert {t["attempt"] for g in done for t in g["tasks"]} == {1}
    assert sorted(count.read_text().split()) == sorted(t["key"] for g in done for t in g["tasks"])


# ---- limits and refused plans ----
def test_a_group_holds_twenty_tasks_unless_the_namespace_says_otherwise(service):
    ns = service.space()
    service.agent(ns)
    many = [
        task("first", "SLEEP: 60"),
        *(task(f"t{i}", "ANSWER: x", depends_on=["first"]) for i in range(20)),
    ]
    body = {"name": "Big", "tasks": many}
    e = refused(service, "POST", f"/namespaces/{ns}/task-groups", body, 422, "too_many_tasks")
    assert e["details"] == {"limit": 20, "tasks": 21} and "at most 20 tasks" in e["message"]
    g = service.group(ns, many[:20])
    e = refused(service, "POST", f"{base(ns, g)}/tasks", {"tasks": many[20:]}, 422, "too_many_tasks")
    assert e["details"] == {"limit": 20, "tasks": 21}
    service.call("PATCH", f"/namespaces/{ns}", {"limits": {"max_tasks_per_group": 21}})
    assert len(service.call("POST", f"{base(ns, g)}/tasks", {"tasks": many[20:]}, 201)["tasks"]) == 21
    service.call("POST", f"{base(ns, g)}/control", {"action": "cancel"})
    assert service.ended(ns, g)["counts"] == {"canceled": 21}


def test_too_many_unfinished_groups_are_refused_until_one_ends(service):
    ns = service.space(limits={"max_active_groups": 1})
    service.agent(ns)
    path, body = f"/namespaces/{ns}/task-groups", {"name": "One", "tasks": [task("only", "SLEEP: 60")]}
    g = service.call("POST", path, body, 201, headers={"Idempotency-Key": "first"})
    e = refused(service, "POST", path, body, 429, "too_many_groups")
    assert e["details"] == {"limit": 1}
    assert service.call("POST", path, body, 200, headers={"Idempotency-Key": "first"})["id"] == g["id"]
    service.call("POST", f"{base(ns, g)}/control", {"action": "pause"})
    refused(service, "POST", path, body, 429, "too_many_groups")  # a paused one is not finished
    service.call("POST", f"{base(ns, g)}/control", {"action": "cancel"})
    service.ended(ns, g)
    again = service.group(ns, [task("only", "ANSWER: x")])
    assert service.ended(ns, again)["status"] == "succeeded"


def test_an_ended_group_goes_on_only_within_the_limit_of_groups(service):
    ns = service.space(limits={"max_active_groups": 1})
    service.agent(ns)
    old = service.group(ns, [task("old", "ANSWER: x")])
    service.ended(ns, old)
    now = service.group(ns, [task("now", "SLEEP: 60")])
    try:
        body = {"tasks": [task("more", "ANSWER: x")]}
        refused(service, "POST", f"{base(ns, old)}/tasks", body, 429, "too_many_groups")
    finally:
        service.call("POST", f"{base(ns, now)}/control", {"action": "cancel"})


def test_a_plan_that_cannot_work_is_refused_and_nothing_is_made(service):
    ns = service.space()
    service.agent(ns)
    bad = {
        "tasks wait for each other: aa → bb → aa": [
            task("aa", "x", depends_on=["bb"]), task("bb", "x", depends_on=["aa"])],
        "'aa' depends on itself": [task("aa", "x", depends_on=["aa"])],
        "'aa' depends on unknown tasks: zz": [task("aa", "x", depends_on=["zz"])],
        "two tasks with the key 'aa'": [task("aa", "x"), task("aa", "y")],
        "unknown agents: ghost": [task("aa", "x"), task("bb", "x", agent="ghost")],
        "unknown sandboxes: ghost": [task("aa", "x", sandbox="ghost")],
        "unknown repositories: ghost": [task("aa", "x", repository="ghost")],
        "only for kind 'code'": [task("aa", "x", kind="ask", repository="ghost")],
        "tasks: ": [],
        "tasks.0.max_attempts": [task("aa", "x", max_attempts=11)],
        "tasks.0.retries": [task("aa", "x", retries=2)],
    }  # fmt: skip
    for text, tasks in bad.items():
        e = refused(
            service,
            "POST",
            f"/namespaces/{ns}/task-groups",
            {"name": "Bad", "tasks": tasks},
            422,
            "invalid_request",
        )
        assert text in e["message"], e
    assert service.call("GET", f"/namespaces/{ns}/task-groups") == {"items": []}


# ---- failures ----
def test_a_failure_skips_what_needs_it_and_the_rest_goes_on(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("bad", "FAIL"), task("child", "ANSWER: x", depends_on=["bad"]),
                           task("grandchild", "ANSWER: x", depends_on=["child"]), task("free", "ANSWER: x"),
                           task("clean", "ANSWER: cleaned", run_if="all_finished",
                                depends_on=["bad", "grandchild"]),
                           task("next", "ANSWER: x", depends_on=["free"])])  # fmt: skip
    done = service.ended(ns, g)
    assert done["status"] == "failed" and done["finished_at"]
    assert done["counts"] == {"failed": 1, "skipped": 2, "succeeded": 3}
    tasks = by_key(done)
    assert (tasks["bad"]["error"], tasks["bad"]["failures"]) == ("scripted failure", 1)
    assert (tasks["child"]["status"], tasks["child"]["error"]) == ("skipped", "prerequisite 'bad' failed")
    assert tasks["grandchild"]["error"] == "prerequisite 'child' was skipped"
    assert tasks["child"]["run_id"] is None and tasks["child"]["attempt"] == 0
    assert tasks["clean"]["output"] == "cleaned"


def test_stop_all_ends_everything_after_the_first_failure(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("bad", f"{hold}\nFAIL"), task("long", "SLEEP: 60"),
                           task("look", "ANSWER: x", review="person"),
                           task("done", "ANSWER: x"),
                           task("later", "ANSWER: x", depends_on=["long"], run_if="all_finished")],
                      on_failure="stop_all")  # fmt: skip
    until_states(service, ns, g, bad="running", long="running", look="in_review", done="succeeded")
    flag.touch()
    done = service.until(lambda: service.call("GET", base(ns, g)), lambda x: x["status"] == "failed")
    assert states(done) == {
        "bad": "failed",
        "long": "canceled",
        "look": "canceled",
        "done": "succeeded",
        "later": "skipped",
    }
    why = "task 'bad' failed (on_failure: stop_all)"
    assert by_key(done)["later"]["error"] == why
    assert {r["task"]: r["status"] for r in runs(service, ns, g)}["long"] == "canceled"


def test_continue_runs_the_dependents_of_a_failed_task(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(
        ns, [task("bad", "FAIL"), task("child", "ANSWER: went on", depends_on=["bad"])], on_failure="continue"
    )
    done = service.ended(ns, g)
    assert done["status"] == "failed" and states(done) == {"bad": "failed", "child": "succeeded"}
    assert by_key(done)["child"]["output"] == "went on"


def test_a_task_whose_agent_is_gone_fails_and_the_rest_goes_on(service):
    ns = service.space()
    service.agent(ns)
    service.agent(ns, "leaver")
    flag, hold = gate(service)
    g = service.group(ns, [task("wait", hold),
                           task("orphan", "ANSWER: x", agent="leaver", depends_on=["wait"]),
                           task("child", "ANSWER: x", depends_on=["orphan"]),
                           task("last", "ANSWER: x", depends_on=["wait"])])  # fmt: skip
    service.call("DELETE", f"/namespaces/{ns}/agents/leaver", want=204)
    flag.touch()
    done = service.ended(ns, g)
    assert states(done) == {"wait": "succeeded", "orphan": "failed", "child": "skipped", "last": "succeeded"}
    assert by_key(done)["orphan"]["error"] == "active agent 'leaver' not found"  # the name the client knows


# ---- again ----
def test_a_person_runs_a_failed_task_again_with_feedback(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("build", "RUN: echo one > a.txt\nFAIL"),
                           task("test", "RUN: cat a.txt", depends_on=["build"]),
                           task("ship", "ANSWER: shipped", depends_on=["test"]),
                           task("other", "ANSWER: x")])  # fmt: skip
    first = service.ended(ns, g)
    assert states(first) == {"build": "failed", "test": "skipped", "ship": "skipped", "other": "succeeded"}
    path = f"{base(ns, g)}/tasks"
    t = service.call("POST", f"{path}/build/retry", {"feedback": f"{hold}\nRUN: echo two >> a.txt"})
    assert t["status"] in ("pending", "ready", "running") and t["failures"] == 0
    seen = until_states(service, ns, g, build="running")
    assert (seen["status"], seen["finished_at"], seen["tasks"][1]["status"]) == ("running", None, "pending")
    refused(service, "POST", f"{path}/build/retry", {}, 409, "conflict")  # it runs
    flag.touch()
    done = service.ended(ns, g)
    tasks = by_key(done)
    assert done["status"] == "succeeded" and (tasks["build"]["attempt"], tasks["other"]["attempt"]) == (2, 1)
    assert tasks["test"]["output"].split() == [
        "one",
        "two",
    ]  # the second attempt went on in the same checkout
    e = refused(service, "POST", f"{path}/build/retry", {"feedback": "again"}, 409, "conflict")
    assert e["details"] == {"tasks": ["test", "ship"]}
    refused(service, "POST", f"{path}/ghost/retry", {}, 404, "not_found")
    assert service.call("POST", f"{path}/ship/retry", {"feedback": "ANSWER: once more"})["attempt"] == 1
    assert by_key(service.ended(ns, g))["ship"]["output"] == "once more"


def test_a_failed_task_runs_again_when_its_dependent_was_canceled_before_it_started(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("build", f"{hold}\nFAIL"), task("extra", "ANSWER: x", depends_on=["build"])])
    service.call("POST", f"{base(ns, g)}/tasks/extra/cancel")
    flag.touch()
    assert by_key(service.ended(ns, g))["extra"]["attempt"] == 0
    service.call("POST", f"{base(ns, g)}/tasks/build/retry", {"feedback": "ANSWER: fixed"})


def test_a_failed_task_is_tried_again_by_itself(service, retried):
    ns, g = retried
    done = service.ended(ns, g)
    tasks = by_key(done)
    assert states(done) == {
        "flaky": "succeeded",
        "after": "succeeded",
        "hopeless": "failed",
        "never": "skipped",
    }
    flaky, hopeless = tasks["flaky"], tasks["hopeless"]
    assert (flaky["attempt"], flaky["failures"], flaky["error"]) == (2, 1, None)
    assert tasks["after"]["output"] == "one"  # what the first attempt made is still there
    assert (hopeless["attempt"], hopeless["failures"]) == (2, 2) and "not configured" in hopeless["error"]
    tries = sorted((r for r in runs(service, ns, g) if r["task"] == "flaky"), key=lambda r: r["created_at"])
    assert [r["status"] for r in tries] == ["failed", "succeeded"] and tries[1]["result"]["thread"]["resumed"]
    told = service.call("GET", f"{base(ns, g)}/tasks/flaky")["feedback"]
    assert "scripted failure" in told
