"""app/scheduler.py: the lifespan stop (SM-3), and the run slots, leases and recovery (R90 review). No Redis and
no Postgres: FakeRedis (tests/fake_store.py), a stand-in session, and stand-in workers or runs."""

import asyncio
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from app import scheduler
from app.utils import redis as redis_keys
from app.utils.redis import k

from .fake_store import FakeRedis


def test_stop_waits_until_the_cancelled_workers_cleaned_up():
    """A worker cut by the stop still closes its run (control channel, lease on the OCE Agent, slot) in its
    `finally` blocks. `stop` returns only after that, so what the lifespan does next sees no half-ended run.
    """
    done = []

    async def worker(n: int) -> None:
        try:
            await asyncio.sleep(60)  # a run under way
        finally:
            await asyncio.sleep(0.01)  # giving the lease and the slot back takes a moment
            done.append(n)

    async def go():
        scheduler._tasks.extend(asyncio.create_task(worker(i)) for i in range(3))
        await asyncio.sleep(0)  # the workers are running
        await scheduler.stop()
        return sorted(done)

    assert asyncio.run(go()) == [0, 1, 2] and scheduler._tasks == [] and scheduler._stop.is_set()


def test_stop_does_not_hang_on_a_worker_that_is_slow_to_end(monkeypatch):
    monkeypatch.setattr(scheduler, "STOP_WAIT_S", 0.05)

    async def slow() -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(0.3)  # a clean-up that takes longer than the stop waits

    async def go():
        task = asyncio.create_task(slow())
        scheduler._tasks.append(task)
        await asyncio.sleep(0)
        await asyncio.wait_for(scheduler.stop(), 0.2)
        return task.done()

    assert asyncio.run(go()) is False


# ---- slots, leases and recovery (R90 review) ----
ACTIVE = ("queued", "running", "waiting", "paused")
WS = uuid.UUID("01a27ee6-dd07-7604-8665-5af59696ae24")


class Db:
    """Stands in for the Postgres session: the runs table and one harness profile."""

    def __init__(self):
        self.runs: dict[uuid.UUID, SimpleNamespace] = {}
        self.harness = SimpleNamespace(max_concurrent=1, timeout_s=600)

    def add(self, status: str, agent_key: str = "coder", **over) -> SimpleNamespace:
        run = SimpleNamespace(**{
            "id": uuid.uuid4(), "workspace_id": WS, "agent_key": agent_key, "harness_key": "code-rw", "status": status,
            "runner": "oce", "error": None, "finished_at": None, "created_at": datetime.now(UTC), **over})  # fmt: skip
        self.runs[run.id] = run
        return run

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return self.runs.get(key) if model is scheduler.Run else self.harness

    async def execute(self, query):
        """The selects of the scheduler: whole rows of active runs, or the columns asked for; `_free_slots` wants the
        runs that no worker has."""
        names = [c["name"] for c in query.column_descriptions]
        if names == ["Run"]:
            return SimpleNamespace(scalars=lambda: [r for r in self.runs.values() if r.status in ACTIVE])
        held = "status" in names  # `_odd`
        rows = [
            r for r in self.runs.values() if (r.status in ACTIVE if held else r.status not in scheduler.HELD)
        ]
        return SimpleNamespace(all=lambda: [tuple(getattr(r, n) for n in names) for r in rows])

    async def commit(self):
        pass


@pytest.fixture
def sched(monkeypatch):
    r, db, emitted, boxes = FakeRedis(), Db(), [], []

    async def emit(run_id, kind, data):
        emitted.append((run_id, kind, data["status"]))

    async def mark_lost(run_id):
        run = db.runs[run_id]
        if run.status not in scheduler.HELD:
            return False
        run.status, run.error, run.finished_at = "failed", scheduler.LOST, datetime.now(UTC)
        return True

    class Box:
        def __init__(self, run_id):
            self.run_id = uuid.UUID(run_id)

        async def close(self):
            boxes.append((self.run_id, db.runs[self.run_id].status))

    for mod in (scheduler, redis_keys):
        monkeypatch.setattr(mod, "redis", lambda: r)
    monkeypatch.setattr(scheduler, "Session", lambda: db)
    monkeypatch.setattr(scheduler, "emit", emit)
    monkeypatch.setattr(scheduler, "_mark_lost", mark_lost)
    monkeypatch.setattr(scheduler.sandbox, "box", lambda run_id, *_: Box(run_id))

    async def no_space(_id):
        return None

    monkeypatch.setattr(scheduler.spaces, "get", no_space)
    scheduler._tasks.clear()
    scheduler._stop.clear()
    return SimpleNamespace(redis=r, db=db, emitted=emitted, boxes=boxes)


async def counts(sched, agent_key: str = "coder") -> list[int]:
    """[runs of the workspace, runs of the agent] as the slot counters say."""
    return [int(await sched.redis.get(key) or 0) for key in redis_keys.slot_keys(str(WS), agent_key)]


async def took(sched, run, lease: bool) -> None:
    """A worker of an earlier process took this run: its slot, the slot mark, and (while it lives) its lease."""
    got = await redis_keys.take_slot(run.id, WS, run.agent_key, age=0, ws_limit=4, agent_limit=4, ttl_s=60,
                                     holder="instance-1", lease_s=60)  # fmt: skip
    assert got == 1
    if not lease:
        await sched.redis.delete(k("lease", run.id))


def line(sched) -> list[uuid.UUID]:
    return [uuid.UUID(x) for x in sched.redis.data.get(k("queue"), [])]


def test_a_run_held_longer_than_the_counters_live_keeps_its_slot(sched, monkeypatch):
    """SLOT-COUNTERS-OUTLIVED-AND-LEAKED (a): a run paused or waiting for a person outlives `timeout_s + 900`."""
    monkeypatch.setattr(scheduler, "BEAT_S", 0.01)
    sched.db.harness.timeout_s = -900 + 0.05  # the counters live 0.05 s without a heartbeat
    run, second, seen, done = sched.db.add("queued"), sched.db.add("queued"), {}, asyncio.Event()

    async def execute(run_id):
        seen["lease at the start"] = await sched.redis.get(k("lease", run_id))
        await asyncio.sleep(0.2)  # held for a person, four times as long as the counters live
        seen["counts"] = await counts(sched)
        seen["second run"] = await scheduler._take(str(second.id))
        scheduler._stop.set()  # the worker ends after this run
        done.set()

    monkeypatch.setattr("app.features.execute.execute", execute)

    async def go():
        worker = asyncio.create_task(scheduler.worker(0))
        await scheduler.enqueue(run)
        await asyncio.wait_for(done.wait(), 5)
        await worker  # its `finally` gives the slot back
        return await counts(sched), await sched.redis.exists(k("lease", run.id)), line(sched)

    after = asyncio.run(go())
    assert seen == {
        "lease at the start": scheduler.settings().instance,
        "counts": [1, 1],
        "second run": None,
    }
    assert after == ([0, 0], 0, [second.id]), "the parked run is woken by the slot that is free"
    assert not asyncio.run(sched.redis.exists(k("slot", run.id))), "given back at the end"


def test_recover_gives_a_lost_run_s_slot_back_exactly_once(sched):
    """SLOT-COUNTERS-OUTLIVED-AND-LEAKED (b), SL-10: a killed process leaves the slot taken; a worker that was
    cancelled gave it back itself, and its run is still `running` in Postgres."""
    killed, cancelled, live = sched.db.add("running"), sched.db.add("waiting"), sched.db.add("paused")
    waiting = sched.db.add("queued")

    async def go():
        await took(sched, killed, lease=False)  # kill -9: no `finally` ran
        await took(sched, live, lease=True)  # a run of an instance that still lives
        before = await counts(sched)
        await scheduler.recover()
        first = await counts(sched), line(sched)
        await scheduler.recover(requeue=False)
        return before, first, await counts(sched), line(sched)

    before, first, again, queue = asyncio.run(go())
    assert before == [2, 2] and first == (
        [1, 1],
        [waiting.id],
    ), "the killed run's slot, and only that one"
    assert again == [1, 1] and queue == [waiting.id], "a second pass gives nothing twice and requeues nothing"
    assert [r.status for r in (killed, cancelled, live, waiting)] == ["failed", "failed", "paused", "queued"]
    assert killed.error == "oce-svc restarted during the run" and killed.finished_at is not None
    assert sorted(e[0] for e in sched.emitted) == sorted([killed.id, cancelled.id])


def test_a_quick_restart_finds_the_lost_runs_on_its_second_look(sched, monkeypatch):
    """SL-10: the killed process's lease lives LEASE_S more, so the look at start sees nothing lost: two more."""
    monkeypatch.setattr(scheduler, "LEASE_S", 0.03)
    monkeypatch.setattr(scheduler, "BEAT_S", 0.01)

    async def worker(n):
        await asyncio.sleep(60)

    monkeypatch.setattr(scheduler, "worker", worker)
    run = sched.db.add("running")

    async def go():
        await took(sched, run, lease=False)
        await sched.redis.set(k("lease", run.id), "killed-instance", ex=0.03)
        await scheduler.start()
        at_start, tasks = run.status, len(scheduler._tasks)
        await asyncio.sleep(0.2)
        later = run.status, await counts(sched)
        await scheduler.stop()
        return at_start, tasks, later

    at_start, tasks, later = asyncio.run(go())
    assert (
        at_start == "running" and later == ("failed", [0, 0]) and sched.emitted[0][::2] == (run.id, "failed")
    )
    assert tasks == scheduler.workers() + 2 and scheduler._tasks == []  # + the second look, + watch


def test_a_start_after_redis_was_away_leaves_the_runs_of_the_others_alone(sched, monkeypatch):
    """C4: their leases are gone, and written again at their next heartbeat. Only what has none then either is lost."""
    monkeypatch.setattr(scheduler, "LEASE_S", 0.1)
    monkeypatch.setattr(scheduler, "BEAT_S", 0.01)

    async def worker(n):
        await asyncio.sleep(60)

    monkeypatch.setattr(scheduler, "worker", worker)
    healthy, dead = sched.db.add("running", runner="codex"), sched.db.add("running")
    waiting, blink = sched.db.add("queued"), sched.db.add(
        "running"
    )  # blink: without a lease at one look only

    async def go():
        for run in (healthy, dead):
            await took(sched, run, lease=False)
        await took(sched, blink, lease=True)
        await scheduler.start()
        at_start = healthy.status, dead.status, line(sched)
        await asyncio.sleep(0.02)
        await sched.redis.set(k("lease", healthy.id), "the-other-instance", ex=60)
        await sched.redis.delete(k("lease", blink.id))
        await asyncio.sleep(0.14)
        await sched.redis.set(k("lease", blink.id), "the-other-instance", ex=60)
        await asyncio.sleep(0.12)
        await scheduler.stop()
        return at_start

    assert asyncio.run(go()) == ("running", "running", [waiting.id])
    assert (healthy.status, blink.status, dead.status) == (
        "running",
        "running",
        "failed",
    ) and sched.boxes == []


def test_one_workspace_s_runs_can_never_hold_every_worker(monkeypatch):
    """SL-8: a run that waits for an OCE Agent slot keeps its worker; other workspaces still get one."""
    s = scheduler.settings()
    monkeypatch.setattr(s, "oce_workers", 4)
    monkeypatch.setattr(s, "max_runs_per_workspace", 4)
    monkeypatch.setattr(s, "oce_max_parallel_tasks", 4)
    assert scheduler.workers() == 9, "a control namespace may have 4 tasks + 4 asks by default (R7)"
    monkeypatch.setattr(s, "max_runs_per_workspace", 12)
    assert scheduler.workers() == 13
    monkeypatch.setattr(s, "oce_workers", 20)
    assert scheduler.workers() == 20


def test_a_namespace_with_a_high_limit_leaves_a_worker_for_the_others(sched, monkeypatch):
    """R31: an admin may raise `max_running_runs` to any number."""
    monkeypatch.setattr(scheduler, "workers", lambda: 3)
    sched.db.harness.max_concurrent = 50

    async def space(_id):
        return SimpleNamespace(limits={"max_running_runs": 50})

    monkeypatch.setattr(scheduler.spaces, "get", space)
    runs = [sched.db.add("queued") for _ in range(4)]

    async def go():
        return [bool(await scheduler._take(str(r.id))) for r in runs], await counts(sched)

    assert asyncio.run(go()) == ([True, True, False, False], [2, 2])


# ---- the queue (R8, R16) ----
def test_a_run_that_was_taken_from_the_queue_and_lost_comes_back(sched):
    """R16: the process was killed between BLPOP and the claim. The run is `queued` and in no list."""
    run = sched.db.add("queued")

    async def go():
        await scheduler.enqueue(run)
        await scheduler.enqueue(run)
        once = line(sched), await scheduler._odd()
        await sched.redis.blpop([k("queue")])
        lost = await scheduler._odd()
        await scheduler.recover(only=lost)
        return once, lost, line(sched)

    assert asyncio.run(go()) == (([run.id], set()), {run.id}, [run.id])


def test_a_worker_that_cannot_read_postgres_keeps_the_run_in_the_queue(sched, monkeypatch):
    run, asked = sched.db.add("queued"), []

    async def away(run_id):
        asked.append(run_id)
        scheduler._stop.set()
        raise ConnectionError("postgres is away")

    async def no_pause(_s):
        pass

    monkeypatch.setattr(scheduler, "_take", away)

    async def go():
        await scheduler.enqueue(run)
        monkeypatch.setattr(scheduler.asyncio, "sleep", no_pause)
        sched.redis.blpop = pop
        await scheduler.worker(0)
        return line(sched)

    async def pop(keys, **_):
        return keys[0], sched.redis.data[keys[0]].pop(0)

    assert asyncio.run(go()) == [run.id] and asked == [str(run.id)]


def test_runs_that_cannot_start_wait_beside_the_queue_oldest_first(sched, monkeypatch):
    """R8: they cost no worker anything, and each free slot wakes the one that has waited longest."""
    monkeypatch.setattr(scheduler.settings(), "max_runs_per_workspace", 2)
    sched.db.harness.max_concurrent = 1
    a, b, c, other = (sched.db.add("queued", key) for key in ("coder", "coder", "coder", "writer"))

    async def go():
        got = [bool(await scheduler._take(str(r.id))) for r in (a, c, b, other)]  # c comes before the older b
        parked = line(sched), await scheduler._odd()
        a.status = "running"
        await redis_keys.give_slot(a.id, WS, "coder")
        woken = line(sched)
        again = await redis_keys.give_slot(a.id, WS, "coder")
        await sched.redis.blpop([k("queue")])
        b.status = "canceled"  # the woken run was canceled meanwhile: the next one gets the place
        dropped = await scheduler._take(str(b.id)), line(sched)
        return got, parked, woken, again, dropped, await counts(sched, "writer")

    got, parked, woken, again, dropped, writer = asyncio.run(go())
    assert got == [True, False, False, True] and parked == (
        [],
        {a.id, other.id},
    ), "those two have no lease: no _work"
    assert woken == [b.id] and again is False and dropped == (None, [c.id]) and writer == [1, 1]


def test_parked_runs_try_again_when_a_wake_up_got_lost(sched):
    runs = [sched.db.add("queued") for _ in range(3)]

    async def go():
        for r in (runs[0], runs[2], runs[1]):
            await scheduler._take(str(r.id))
        await redis_keys.unpark()
        return line(sched)

    assert asyncio.run(go()) == [runs[1].id, runs[2].id]


def test_the_slot_of_a_run_that_ended_while_redis_was_away_is_given_back(sched):
    """R17: its end is stored, so `recover` does not look at it; the heartbeats of other runs kept the counter alive."""
    ended, live, cut = sched.db.add("running"), sched.db.add("running"), sched.db.add("queued")

    async def go():
        await took(sched, ended, lease=False)
        await took(sched, live, lease=True)
        await took(sched, cut, lease=False)  # the worker died before it claimed the run
        ended.status = "succeeded"
        await scheduler._free_slots()
        return await counts(sched)

    assert asyncio.run(go()) == [1, 1] and ended.status == "succeeded" and sched.emitted == []


def test_the_worker_gives_the_slot_back_when_the_lease_cannot_be_deleted(sched, monkeypatch):
    run = sched.db.add("queued")

    async def execute(_id):
        async def away(*_keys):
            raise ConnectionError("redis is away")

        sched.redis.delete, real = away, sched.redis.delete
        asyncio.get_running_loop().call_later(0.01, setattr, sched.redis, "delete", real)

    monkeypatch.setattr("app.features.execute.execute", execute)
    gave = []

    async def give_slot(run_id, *_):
        gave.append(run_id)

    monkeypatch.setattr(scheduler.queue, "give_slot", give_slot)

    async def go():
        await scheduler._work(*await scheduler._take(str(run.id)))

    asyncio.run(go())
    assert gave == [str(run.id)]


# ---- lost runs (R23, R30) ----
def test_the_sandbox_of_a_lost_run_is_removed_before_its_end_is_told(sched):
    code, chat = sched.db.add("running", runner="codex"), sched.db.add("running")
    asyncio.run(scheduler.recover())
    assert sched.boxes == [(code.id, "running")], "removed while nobody knows yet that the run is over"
    assert (code.status, chat.status) == ("failed", "failed")


def test_a_run_that_ends_while_recover_looks_keeps_its_end(sched, monkeypatch):
    run = sched.db.add("running", runner="codex")

    class Box:
        async def close(self):
            run.status = "succeeded"  # its worker stores the end in this moment
            raise RuntimeError("no such container")

    monkeypatch.setattr(scheduler.sandbox, "box", lambda *_: Box())

    async def go():
        await took(sched, run, lease=False)
        await scheduler.recover()
        return await counts(sched)

    assert asyncio.run(go()) == [1, 1], "its own worker gives the slot back"
    assert run.status == "succeeded" and sched.emitted == []
