"""What waits and what does not, on the real service: a task whose agent finds no free slot in OpenClaw Enterprise (C1),
a group whose checkouts are being cleaned up (C5), and the order of the events of two senders (C3)."""

import asyncio
import threading
import time
import uuid

import asyncpg
import httpx
import pytest
from app.utils import events, occ
from redis.asyncio import Redis as AsyncRedis

from ..fake_occ import FakeOcc
from ..fake_occ_chat import reply
from .conftest import REDIS, free_port, rows, task
from .test_services import Site
from .test_tasks import base, by_key, refused, states, until_states
from .test_tasks_events import all_events

go = threading.Event()


class Talk(dict):
    """Every agent's answer; HOLD waits for `go`."""

    def get(self, *_):
        return [self.turn]

    def turn(self, body: dict):
        if "HOLD" in body["messages"][-1]["content"]:
            go.wait(30)
        return reply("Done.")


@pytest.fixture
def oce(service):
    """OpenClaw Enterprise with two slots; a question waits one second for one."""
    fake = FakeOcc()
    fake.deploy_steps, fake.chat_scripts = [], Talk()

    def over_http(req: dict):
        r = fake.handle(httpx.Request(req["method"], fake.url + req["target"], headers=req["headers"], content=req["body"]))  # fmt: skip
        return r.status_code, {"content-type": r.headers.get("content-type", "application/json")}, r.content

    go.clear()
    with Site(over_http) as site:
        service.stop()
        service.start(
            OCC_URL=site.url, OCC_API_KEY=occ.TEST_KEY, OCE_MAX_RUNNING_AGENTS="2", OCE_DEPLOY_WAIT_S="5"
        )
        try:
            yield fake
        finally:
            go.set()
            service.stop()
            service.start()


def now(service, group: dict, key: str) -> None:
    """Do not wait for the task's next try."""
    rows(service, "UPDATE oce.tasks SET not_before = now() WHERE group_id = $1 AND key = $2 AND status = 'ready'",
         uuid.UUID(group["id"]), key)  # fmt: skip


def test_a_task_without_a_free_slot_waits_and_the_group_goes_on(service, oce):
    ns = service.space()
    for key in ("one", "two", "three"):
        service.agent(ns, key)
    g = service.group(ns, [task("aa", "HOLD", kind="ask", agent="one", priority=1),
                           task("bb", "HOLD", kind="ask", agent="two", priority=1)])  # fmt: skip
    service.until(lambda: len(oce.calls("POST", "/agents/[^/]+/chat")), lambda n: n == 2)
    more = [
        task("cc", "Go", kind="ask", agent="three"),
        task("dd", "Go", kind="ask", agent="one", depends_on=["cc"]),
    ]
    service.call("POST", f"{base(ns, g)}/tasks", {"tasks": more}, 201)
    waits = by_key(until_states(service, ns, g, cc="ready"))
    c = waits["cc"]
    assert (c["error"], c["failures"], c["attempt"]) == ("all agent slots are busy: try again", 0, 1)
    assert c["not_before"] and c["result"]["waited_s"] >= 30 and waits["dd"]["status"] == "pending"
    run = service.call("GET", f"/namespaces/{ns}/runs/{c['run_id']}")
    assert (run["status"], run["result"]) == ("failed", {"refused": True})
    go.set()
    now(service, g, "cc")
    done = service.ended(ns, g)
    assert (
        states(done) == dict.fromkeys(("aa", "bb", "cc", "dd"), "succeeded")
        and by_key(done)["cc"]["result"] == {}
    )
    said = [(kind, d["status"]) if kind == "task.finished" else (kind, None)
            for _, kind, d in all_events(service, ns, g) if d.get("task") == "cc"]  # fmt: skip
    assert said == [("task.started", None), ("task.retrying", None), ("task.started", None), ("task.finished", "succeeded")]  # fmt: skip


def test_a_task_waits_while_openclaw_enterprise_is_away(service):
    service.stop()
    service.start(OCC_URL=f"http://127.0.0.1:{free_port()}", OCC_API_KEY=occ.TEST_KEY)
    try:
        ns = service.space()
        service.agent(ns)
        g = service.group(ns, [task("only", "Go", kind="ask")])
        only = by_key(until_states(service, ns, g, only="ready"))["only"]
        while not only["error"]:
            only = by_key(service.call("GET", base(ns, g)))["only"]
        assert only["error"] == occ.NOT_REACHABLE and only["failures"] == 0
        service.call("POST", f"{base(ns, g)}/control", {"action": "cancel"})
        assert states(service.ended(ns, g)) == {"only": "canceled"}
    finally:
        service.stop()
        service.start()


def test_a_group_that_is_cleaned_up_holds_up_nobody(service):
    ns = service.space()
    service.agent(ns)
    old = service.group(ns, [task("only", "ANSWER: x")])
    service.ended(ns, old)
    held, free = threading.Event(), threading.Event()

    async def cleaner():
        """The transaction of task_engine._clean while it deletes the checkouts."""
        c = await asyncpg.connect(service.env["OCE_DATABASE_URL"].replace("+asyncpg", ""))
        try:
            async with c.transaction():
                await c.execute(
                    "SELECT 1 FROM oce.task_groups WHERE id = $1 FOR UPDATE", uuid.UUID(old["id"])
                )
                held.set()
                await asyncio.to_thread(free.wait, 30)
        finally:
            await c.close()

    t = threading.Thread(target=lambda: asyncio.run(cleaner()))
    t.start()
    try:
        assert held.wait(10)
        start = time.monotonic()
        got = refused(service, "POST", f"{base(ns, old)}/tasks/only/retry", None, 409, "conflict")
        assert "cleaned up" in got["message"]
        foreign = {"id": old["id"]}  # another namespace's call does not touch it, whoever has it
        refused(
            service, "POST", f"{base(service.space(), foreign)}/tasks/only/cancel", None, 404, "not_found"
        )
        refused(
            service, "POST", f"{base(ns, old)}/tasks", {"tasks": [task("xx", "ANSWER: x")]}, 409, "conflict"
        )
        new = service.group(ns, [task("only", "ANSWER: x")])
        assert service.ended(ns, new)["status"] == "succeeded" and time.monotonic() - start < 15
    finally:
        free.set()
        t.join()
    service.call("POST", f"{base(ns, old)}/tasks/only/retry")
    assert service.ended(ns, old)["status"] == "succeeded"


def test_the_events_of_many_senders_are_in_the_order_of_their_numbers(service, monkeypatch):
    """The script on a real Redis, also when that lost its data."""

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        def add(self, _): ...

        async def commit(self): ...

    source = uuid.uuid4()

    async def send():
        r = AsyncRedis.from_url(REDIS, decode_responses=True, max_connections=1000)
        monkeypatch.setattr(events, "redis", lambda: r)
        monkeypatch.setattr(events, "Session", Db)
        try:
            sent = await asyncio.gather(*(events.emit(source, "delta", {"n": n}, last=7) for n in range(200)))
            stream = await r.xrange(f"oce:run:{source}:events")
            return sent, [int(f["seq"]) for _, f in stream], events._parse(stream[0][1])
        finally:
            await r.delete(f"oce:run:{source}:events", f"oce:run:{source}:seq")
            await r.aclose()

    sent, stream, first = asyncio.run(send())
    assert stream == sorted(sent) == list(range(8, 208)), "every number once, in order"
    assert first["type"] == "delta" and set(first["data"]) == {"n"}
