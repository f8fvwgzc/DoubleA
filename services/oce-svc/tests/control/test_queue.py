"""The run queue and the slots on a real Redis, the limits of an instance, and lost connections (app/scheduler.py,
app/utils/redis.py)."""

import asyncio
import threading
import uuid

import httpx
import pytest
from app.utils import redis as queue
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

from .conftest import ADMIN, REDIS, Service, free_port, task
from .test_ask import frames
from .test_model_proxy import held
from .test_tasks import base, gate, states, until_states

WS = "ws-1"


# ---------- the scripts ----------
@pytest.fixture
def scripts(service, monkeypatch):
    """Run a coroutine function with the scripts of utils/redis.py on keys of its own."""
    prefix = f"test-{uuid.uuid4().hex}"
    monkeypatch.setattr(queue, "k", lambda *parts: ":".join((prefix, *map(str, parts))))

    def run(test):
        async def go():
            r = AsyncRedis.from_url(REDIS, decode_responses=True)
            monkeypatch.setattr(queue, "redis", lambda: r)
            try:
                return await test(r)
            finally:
                await r.aclose()

        return asyncio.run(go())

    return run


async def take(run: str, age: float, agent: str = "a", ws_limit: int = 2, agent_limit: int = 2) -> int:
    return await queue.take_slot(run, WS, agent, age=age, ws_limit=ws_limit, agent_limit=agent_limit, ttl_s=60,
                                 holder="me", lease_s=30)  # fmt: skip


def test_a_run_is_in_the_queue_once(scripts):
    async def go(r):
        line = queue.k("queue")
        first = [await queue.enqueue(x, WS, "a") for x in ("1", "2", "1")]
        assert first == [True, True, False] and await r.lrange(line, 0, -1) == ["1", "2"]
        await r.delete(line)
        assert await take("0", 0, ws_limit=1) == 1
        assert [await take("1", 1, ws_limit=1), await take("2", 2, ws_limit=1, agent_limit=1)] == [0, 0]
        for x in ("1", "2"):  # parked for the workspace, and for the agent
            assert await queue.is_queued(x, WS, "a") and not await queue.enqueue(x, WS, "a")
        assert not await queue.is_queued("3", WS, "a") and await r.llen(line) == 0
        await queue.unpark()
        assert (
            sorted(await r.lrange(line, 0, -1)) == ["1", "2"] and await r.keys(queue.k("parked", "*")) == []
        )

    scripts(go)


def test_a_slot_is_taken_and_given_back_once_and_wakes_the_oldest(scripts):
    async def go(r):
        line, counters = queue.k("queue"), queue.slot_keys(WS, "a")
        assert [await take(x, i) for i, x in enumerate(("1", "2", "1"))] == [1, 1, -1]
        assert await r.mget(counters) == ["2", "2"] and await r.get(queue.k("lease", "1")) == "me"
        assert min([await r.ttl(x) for x in (*counters, queue.k("slot", "1"), queue.k("lease", "1"))]) > 20
        assert [await take(x, age, agent_limit=9) for x, age in (("5", 5), ("4", 4), ("3", 3))] == [0, 0, 0]
        assert await queue.give_slot("1", WS, "a") and not await queue.give_slot("1", WS, "a")
        assert await r.mget(counters) == ["1", "1"] and await r.lrange(line, 0, -1) == ["3"]
        await queue.wake(WS, "a")  # "3" was canceled
        assert await r.lrange(line, 0, -1) == ["4", "3"]
        assert await queue.give_slot("2", WS, "a") and await r.mget(counters) == [None, None]
        assert await r.lrange(line, 0, -1) == ["5", "4", "3"]

    scripts(go)


def test_a_busy_agent_does_not_hold_up_the_others(scripts):
    async def go(r):
        line = queue.k("queue")
        assert await take("1", 1, agent_limit=1) == 1 and await take("2", 2, "b") == 1
        assert [await take("3", 3, agent_limit=1), await take("4", 4, "b")] == [
            0,
            0,
        ], "its agent, the workspace"
        assert await take("5", 5, "c") == 0
        await queue.give_slot("2", WS, "b")
        assert await r.lrange(line, 0, -1) == ["4"]
        await r.delete(line)
        assert (
            await take("6", 0, agent_limit=1) == 0
        )  # it was woken, but its agent is busy: the place goes on
        assert await r.lrange(line, 0, -1) == ["5"]

    scripts(go)


def test_a_run_with_a_low_limit_does_not_hide_the_others_of_its_agent(scripts):
    """The limit is the run's own (its harness or sandbox): one agent may chat 4 times at once, but write code once."""

    async def go(r):
        line = queue.k("queue")

        async def waiting() -> list[str]:
            return await r.lrange(line, 0, -1)

        assert [await take(str(i), i, ws_limit=9, agent_limit=4) for i in range(4)] == [1] * 4
        assert await take("code", 5, ws_limit=9, agent_limit=1) == 0
        assert await take("chat", 6, ws_limit=9, agent_limit=4) == 0
        await queue.give_slot("0", WS, "a")
        assert await waiting() == ["chat"], "three still run: only the chat can start"
        await r.delete(line)
        assert await take("chat", 6, ws_limit=9, agent_limit=4) == 1
        for x in ("1", "2", "3"):
            await queue.give_slot(x, WS, "a")
            assert await waiting() == []
        await queue.give_slot("chat", WS, "a")
        assert await waiting() == ["code"] and await r.keys(queue.k("parked*")) == []

    scripts(go)


def test_a_woken_run_that_cannot_start_gives_the_place_to_one_that_can(scripts):
    """Two places got free, and the code run was the oldest that could start; then a chat was faster."""

    async def go(r):
        line = queue.k("queue")
        assert [await take(str(i), i, ws_limit=9, agent_limit=2) for i in range(2)] == [1, 1]
        for x, age, limit in (("code", 3, 1), ("one", 4, 2), ("two", 5, 2)):
            assert await take(x, age, ws_limit=9, agent_limit=limit) == 0
        await queue.give_slot("0", WS, "a")
        await queue.give_slot("1", WS, "a")
        assert await r.lrange(line, 0, -1) == ["code", "one"]
        await r.delete(line)
        assert await take("one", 4, ws_limit=9, agent_limit=2) == 1
        assert await take("code", 3, ws_limit=9, agent_limit=1) == 0
        assert await r.lrange(line, 0, -1) == [
            "two"
        ], "not `code` again: those two would wake each other for ever"
        await r.delete(line)
        assert await take("two", 5, ws_limit=9, agent_limit=2) == 1 and await r.lrange(line, 0, -1) == []

    scripts(go)


def test_a_task_starts_at_once_beside_one_whose_sandbox_is_at_its_limit(service):
    ns = service.space()
    service.agent(ns)
    for key, most in (("one", 1), ("two", 2)):
        service.call("PUT", f"/namespaces/{ns}/sandboxes/{key}", {"max_concurrent": most})
    flags = [gate(service) for _ in range(2)]
    g = service.group(ns, [task("aa", flags[0][1], sandbox="two"), task("bb", flags[1][1], sandbox="two")])
    until_states(service, ns, g, aa="running", bb="running")
    for key, sandbox in (("slow", "one"), ("fast", "two")):  # in this order: `slow` waits longer
        service.call(
            "POST", f"{base(ns, g)}/tasks", {"tasks": [task(key, "ANSWER: x", sandbox=sandbox)]}, 201
        )
        until_states(service, ns, g, **{key: "running"})
    flags[0][0].touch()
    until_states(service, ns, g, fast="succeeded", bb="running")  # there is one place, and `slow` needs both
    flags[1][0].touch()
    assert set(states(service.ended(ns, g)).values()) == {"succeeded"}


# ---------- the limits of an instance ----------
@pytest.fixture
def small(service):
    """A second instance with low limits, on the same database and Redis."""
    other = Service(service.tmp, service.env, free_port(), service.world_port)
    other.start(OCE_MAX_QUEUED_RUNS="2", OCE_MAX_STREAMS="2")
    yield other
    other.http.close()
    other.stop()


def test_a_namespace_has_only_so_many_waiting_runs(service, small):
    ns, free = service.space(limits={"max_running_runs": 1}), service.space()
    service.agent(ns)
    service.agent(free)
    path, key = f"/namespaces/{ns}/agents/coder/ask", {"Idempotency-Key": "first"}
    with held(service, ns):
        waits = [small.call("POST", path, {"message": "x"}, 202, headers=h)["id"] for h in (key, {})]
        e = small.call("POST", path, {"message": "x"}, 429)["error"]
        assert (e["code"], e["details"]) == ("too_many_runs", {"limit": 2})
        assert (
            small.call("POST", path, {"message": "x"}, 202, headers=key)["id"] == waits[0]
        )  # it is made already
        done = small.call("POST", f"/namespaces/{free}/agents/coder/ask", {"message": "x", "wait_s": 30})
        assert done["status"] == "failed"  # it ran at once: OpenClaw Enterprise is not connected here
        small.call("POST", f"/namespaces/{ns}/runs/{waits[0]}/control", {"action": "stop"})
        waits.append(small.call("POST", path, {"message": "x"}, 202)["id"])
    for run in waits[1:]:  # they were parked, and start when there is a place
        got = service.call("GET", f"/namespaces/{ns}/runs/{run}", params={"wait_s": 30})
        assert got["status"] == "failed" and got["started_at"], got


def test_an_instance_has_only_so_many_open_event_streams(service, small):
    ns = service.space()
    service.agent(ns)
    with held(service, ns) as (_, run):
        url, headers = f"{small.base}/v1/namespaces/{ns}/runs/{run}/events", {"x-api-key": ADMIN}
        with httpx.stream("GET", url, headers=headers) as one:
            with httpx.stream("GET", url, headers=headers) as two:
                assert (one.status_code, two.status_code) == (200, 200)
                e = small.call("GET", f"/namespaces/{ns}/runs/{run}/events", want=429)["error"]
                assert (e["code"], e["details"]) == ("too_many_streams", {"limit": 2})
                assert small.call("GET", f"/namespaces/{ns}/runs/{run}")["status"] == "running"

            def again() -> int:
                with httpx.stream("GET", url, headers=headers) as r:
                    return r.status_code

            service.until(again, lambda status: status == 200)  # the place of the closed one is free


def test_an_instance_stops_in_time_while_someone_waits(service, small):
    ns = service.space()
    service.agent(ns)
    with held(service, ns) as (_, run):
        url, seen = f"{small.base}/v1/namespaces/{ns}/runs/{run}", []

        def wait() -> None:
            try:
                seen.append(
                    httpx.get(
                        url, params={"wait_s": 300}, headers={"x-api-key": ADMIN}, timeout=60
                    ).status_code
                )
            except httpx.HTTPError as e:
                seen.append(type(e).__name__)

        t = threading.Thread(target=wait)
        t.start()
        service.until(lambda: "wait_s=300" if t.is_alive() else "", bool)
        small.proc.terminate()
        small.proc.wait(8)
        t.join(5)
        assert seen and seen != [200]
        assert service.call("GET", f"/namespaces/{ns}/runs/{run}")["status"] == "running", "another one's run"


# ---------- a lost connection (R18) ----------
def test_a_run_can_be_stopped_after_its_connection_was_lost(service):
    ns = service.space()
    service.agent(ns)
    with held(service, ns) as (_, run):
        Redis.from_url(REDIS).client_kill_filter(_type="pubsub")
        path = f"/namespaces/{ns}/runs/{run}"
        service.call("POST", f"{path}/control", {"action": "stop", "user": "ann"})
        assert service.call("GET", path, params={"wait_s": 30})["status"] == "canceled"
        assert frames(service.call("GET", f"{path}/events"))[-1][2]["status"] == "canceled"
