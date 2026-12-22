"""A task group's event stream (R91), and what a restart or a burst of calls does to the groups."""

import json
import uuid
from collections.abc import Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor

import httpx
from redis import Redis

from .conftest import ADMIN, REDIS, rows, task
from .test_tasks import base, by_key, gate, states, until_states


def frames(lines: Iterable[str]) -> Iterator[tuple[int, str, dict]]:
    """(id, event, data) of a server-sent event stream."""
    got: dict[str, str] = {}
    for line in lines:
        if line:
            name, _, value = line.partition(": ")
            got[name] = value
        elif "id" in got:
            yield int(got["id"]), got["event"], json.loads(got["data"])
            got = {}


def stream(service, ns: str, group: dict, last: int | None = None, timeout: float = 30, **params):
    headers = {"x-api-key": ADMIN} | ({"Last-Event-ID": str(last)} if last is not None else {})
    url = f"{service.base}/v1{base(ns, group)}/events"
    return httpx.stream("GET", url, headers=headers, params=params, timeout=timeout)


def all_events(service, ns: str, group: dict, last: int | None = None, **more) -> list[tuple[int, str, dict]]:
    """Until the service ends the stream."""
    with stream(service, ns, group, last, **more) as r:
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        return list(frames(r.iter_lines()))


# ---- events ----
def test_events_go_on_after_a_lost_connection_and_after_a_retry(service):
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("aa", hold), task("bb", "FAIL", depends_on=["aa"])])
    with stream(service, ns, g) as r:
        first = []
        for f in frames(r.iter_lines()):
            first.append(f)
            if f[1] == "task.started":
                break
    flag.touch()
    rest = all_events(service, ns, g, last=first[-1][0])  # live, until the group ends
    whole = first + rest
    assert [n for n, _, _ in whole] == list(range(1, len(whole) + 1))  # no gap, nothing twice
    assert [(kind, d.get("task"), d.get("status")) for _, kind, d in whole if kind != "group.created"] == [
        ("task.started", "aa", None), ("task.finished", "aa", "succeeded"), ("task.started", "bb", None),
        ("task.finished", "bb", "failed"), ("group.finished", None, "failed")]  # fmt: skip
    assert all_events(service, ns, g) == whole and all_events(service, ns, g, since=3) == whole[3:]

    service.call("POST", f"{base(ns, g)}/tasks/bb/retry", {"feedback": "ANSWER: fixed"})
    again = all_events(service, ns, g, last=whole[-1][0])
    assert again[0][0] == whole[-1][0] + 1 and "task.retry" in [kind for _, kind, _ in again]
    assert again[-1][1:] == ("group.finished", {"status": "succeeded", "counts": {"succeeded": 2}})
    assert all_events(service, ns, g) == whole + again


def test_a_reconnect_after_the_end_ends_at_once(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("only", "ANSWER: x")])
    last = all_events(service, ns, g)[-1]
    assert last[1] == "group.finished"
    assert all_events(service, ns, g, last=last[0], timeout=3) == []


def test_a_stream_ends_also_when_the_last_event_is_not_the_end(service):
    """An event may come after the end, and the end may never have been told: the process died in between (R25)."""
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("only", "ANSWER: x")])
    whole = all_events(service, ns, g)
    source, last, queue = uuid.UUID(g["id"]), whole[-1][0], Redis.from_url(REDIS)
    key = f"oce:run:{source}"
    queue.xadd(f"{key}:events", {"seq": queue.incr(f"{key}:seq"), "type": "task.reviewed", "data": "{}"})
    assert [kind for _, kind, _ in all_events(service, ns, g, timeout=3)][-2:] == [
        "group.finished",
        "task.reviewed",
    ]
    assert all_events(service, ns, g, last=last + 1, timeout=3) == []

    rows(service, "DELETE FROM oce.run_events WHERE run_id = $1 AND type = 'group.finished'", source)
    rows(
        service,
        "UPDATE oce.task_groups SET finished_at = finished_at - interval '1 minute' WHERE id = $1",
        source,
    )
    (end,) = all_events(service, ns, g, last=last + 1, timeout=3)
    assert end == (last + 2, *whole[-1][1:])
    assert all_events(service, ns, g, last=end[0], timeout=3) == []


def test_events_go_on_after_redis_lost_its_data(service):
    """The numbers of a run and of its group go on, so a reader that is connected, or comes back, gets the end."""
    ns = service.space()
    service.agent(ns)
    flag, hold = gate(service)
    g = service.group(ns, [task("aa", hold), task("bb", "ANSWER: x", depends_on=["aa"])])
    with stream(service, ns, g) as r:
        live = frames(r.iter_lines())
        before = [next(live), next(live)]
        assert [kind for _, kind, _ in before] == ["group.created", "task.started"]
        run = before[1][2]["run_id"]
        path, query = (
            f"/namespaces/{ns}/runs/{run}/events",
            "SELECT seq, type FROM oce.run_events WHERE run_id = $1",
        )
        seen = service.until(
            lambda: [tuple(x) for x in rows(service, query, uuid.UUID(run))],
            lambda x: "thread.started" in [kind for _, kind in x],
        )
        queue = Redis.from_url(REDIS)
        assert (
            queue.delete(*(f"oce:run:{x}:{part}" for x in (g["id"], run) for part in ("seq", "events"))) == 4
        )
        flag.touch()
        whole = before + list(live)
    assert [n for n, _, _ in whole] == list(range(1, len(whole) + 1)) and whole[-1][1] == "group.finished"
    assert all_events(service, ns, g) == whole

    last = max(n for n, _ in seen)
    rest = list(frames(service.call("GET", path, headers={"Last-Event-ID": str(last)}).splitlines()))
    assert rest[0][0] > last and rest[-1][1] == "run.finished"
    stored = [tuple(x) for x in rows(service, f"{query} ORDER BY seq", uuid.UUID(run))]
    assert stored[: len(seen)] == sorted(seen) and stored[-1] == (rest[-1][0], "run.finished")


def test_every_task_that_ends_says_so(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("good", "ANSWER: x", review="person"),
                           task("bad", "ANSWER: x", review="person"),
                           task("dropped", "ANSWER: x", review="person"),
                           task("skipped", "ANSWER: x", depends_on=["bad"])])  # fmt: skip
    until_states(service, ns, g, good="in_review", bad="in_review", dropped="in_review")
    path = f"{base(ns, g)}/tasks"
    service.call("POST", f"{path}/dropped/cancel")
    service.call("POST", f"{path}/good/review", {"decision": "approve"})
    service.call("POST", f"{path}/bad/review", {"decision": "reject"})
    ends = {d["task"]: d["status"] for _, kind, d in all_events(service, ns, g) if kind == "task.finished"}
    assert ends == {"good": "succeeded", "bad": "failed", "dropped": "canceled", "skipped": "skipped"}


# ---- restarts ----
def test_a_group_goes_on_after_a_restart_and_nothing_runs_twice(service):
    ns = service.space()
    service.agent(ns)
    count = service.tmp / f"restart-{ns}"

    def work(key: str, steps: str = "", **more) -> dict:
        return task(key, f"RUN: echo {key} >> {count}\n{steps}", **more)

    g = service.group(ns, [work("first"), work("cut", "SLEEP: 3", depends_on=["first"], max_attempts=2),
                           work("last", depends_on=["cut", "look"]), work("look", review="person"),
                           work("once", "SLEEP: 60")])  # fmt: skip
    resting = service.group(
        ns, [work("rests", depends_on=["talk"]), task("talk", "ANSWER: x", review="person")]
    )
    service.call("POST", f"{base(ns, resting)}/control", {"action": "pause"})
    service.until(
        lambda: count.read_text().split() if count.exists() else [], lambda x: {"cut", "once"} <= set(x)
    )
    before = until_states(service, ns, g, look="in_review", cut="running", once="running")
    service.stop()
    service.start()
    # lost at two looks, 40 s apart (app/scheduler.py)
    seen = service.until(
        lambda: service.call("GET", base(ns, g)), lambda x: states(x)["once"] == "failed", wait_s=60
    )
    assert (states(seen)["look"], states(seen)["first"]) == ("in_review", "succeeded")
    assert by_key(seen)["first"] == by_key(before)["first"]
    assert service.call("GET", base(ns, resting))["status"] == "paused"
    service.call("POST", f"{base(ns, g)}/tasks/look/review", {"decision": "approve"})
    done = service.ended(ns, g)
    tasks = by_key(done)
    assert states(done) == {
        "first": "succeeded",
        "cut": "succeeded",
        "last": "succeeded",
        "look": "succeeded",
        "once": "failed",
    }
    # only a task that may be tried again runs again
    assert (tasks["once"]["attempt"], tasks["once"]["error"]) == (1, "oce-svc restarted during the run")
    assert {k: t["attempt"] for k, t in tasks.items()} == {
        "first": 1,
        "cut": 2,
        "last": 1,
        "look": 1,
        "once": 1,
    }
    ran = count.read_text().split()
    assert {k: ran.count(k) for k in set(ran)} == {k: t["attempt"] for k, t in tasks.items()}
    numbers = [n for n, _, _ in all_events(service, ns, g)]
    assert numbers == list(range(1, len(numbers) + 1))


def test_the_service_stops_in_time_while_someone_reads_events(service):
    ns = service.space()
    service.agent(ns)
    g = service.group(ns, [task("only", "ANSWER: x", review="person")])
    service.ended(ns, g)
    try:
        with stream(service, ns, g) as r:
            events = frames(r.iter_lines())  # held: the connection stays open
            next(events)
            service.proc.terminate()
            service.proc.wait(5)
    finally:  # the stream is closed now, so it can end
        service.stop()
        service.start()


def test_many_groups_at_the_same_moment_are_all_made(service):
    ns = service.space(limits={"max_active_groups": 100})
    service.agent(ns)

    def create(n: int) -> int:
        body = {"name": f"Group {n}", "tasks": [task("only", "ANSWER: x")]}
        headers = {"x-api-key": ADMIN, "Idempotency-Key": f"burst-{n}"}
        return httpx.post(
            f"{service.base}/v1/namespaces/{ns}/task-groups", json=body, headers=headers, timeout=10
        ).status_code

    try:
        with ThreadPoolExecutor(24) as pool:
            assert list(pool.map(create, range(24))) == [201] * 24
    finally:
        service.proc.kill()
        service.proc.wait()
        service.start()
