"""app/scheduler.py: the lifespan stop (SM-3), and the run slots, leases and recovery (R90 review). No Redis and
no Postgres: FakeRedis (tests/fake_store.py), a stand-in session, and stand-in workers or runs."""

import asyncio
import uuid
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

    def add(self, status: str, agent_key: str = "coder") -> SimpleNamespace:
        run = SimpleNamespace(id=uuid.uuid4(), workspace_id=WS, agent_key=agent_key, harness_key="code-rw",
                              status=status, error=None, finished_at=None)  # fmt: skip
        self.runs[run.id] = run
        return run

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, model, key):
        return self.runs.get(key) if model is scheduler.Run else self.harness

    async def execute(self, _query):
        return SimpleNamespace(scalars=lambda: [r for r in self.runs.values() if r.status in ACTIVE])

    async def commit(self):
        pass


@pytest.fixture
def sched(monkeypatch):
    r, db, emitted = FakeRedis(), Db(), []

    async def emit(run_id, kind, data):
        emitted.append((run_id, kind, data["status"]))

    for mod in (scheduler, redis_keys):  # redis_keys: take_slot and give_slot
        monkeypatch.setattr(mod, "redis", lambda: r)
    monkeypatch.setattr(scheduler, "Session", lambda: db)
    monkeypatch.setattr(scheduler, "emit", emit)
    scheduler._tasks.clear()
    scheduler._stop.clear()
    return SimpleNamespace(redis=r, db=db, emitted=emitted)


async def counts(sched, agent_key: str = "coder") -> list[int]:
    """[runs of the workspace, runs of the agent] as the slot counters say."""
    return [int(await sched.redis.get(key) or 0) for key in redis_keys.slot_keys(str(WS), agent_key)]


async def took(sched, run, lease: bool) -> None:
    """A worker of an earlier process took this run: its slot, the slot mark, and (while it lives) its lease."""
    assert await redis_keys.take_slot(str(WS), run.agent_key, 4, 4, 60)
    await sched.redis.set(k("slot", run.id), "1", ex=60)
    if lease:
        await sched.redis.set(k("lease", run.id), "instance-1", ex=60)


def test_a_run_held_longer_than_the_counters_live_keeps_its_slot(sched, monkeypatch):
    """SLOT-COUNTERS-OUTLIVED-AND-LEAKED (a): a run paused or waiting for a person outlives `timeout_s + 900`."""
    monkeypatch.setattr(scheduler, "BEAT_S", 0.01)
    sched.db.harness.timeout_s = -900 + 0.05  # the counters live 0.05 s without a heartbeat
    run, second, seen, done = sched.db.add("queued"), sched.db.add("queued"), {}, asyncio.Event()

    async def execute(run_id):
        seen["lease at the start"] = await sched.redis.get(k("lease", run_id))
        await asyncio.sleep(0.2)  # held for a person, four times as long as the counters live
        seen["counts"] = await counts(sched)
        seen["second run"] = (await scheduler._take(str(second.id)))[1]
        done.set()

    monkeypatch.setattr("app.features.execute.execute", execute)

    async def go():
        worker = asyncio.create_task(scheduler.worker(0))
        await scheduler.enqueue(run.id)
        await asyncio.wait_for(done.wait(), 5)
        await asyncio.sleep(0.02)  # the worker's `finally` gives the slot back
        scheduler._stop.set()
        await worker
        return await counts(sched), await sched.redis.exists(k("lease", run.id))

    after = asyncio.run(go())
    assert seen == {
        "lease at the start": scheduler.settings().instance,
        "counts": [1, 1],
        "second run": False,
    }
    assert after == ([0, 0], 0) and not asyncio.run(
        sched.redis.exists(k("slot", run.id))
    ), "given back at the end"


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
        first = await counts(sched), list(sched.redis.data.get(k("queue"), []))
        await scheduler.recover(requeue=False)
        return before, first, await counts(sched), list(sched.redis.data.get(k("queue"), []))

    before, first, again, queue = asyncio.run(go())
    assert before == [2, 2] and first == (
        [1, 1],
        [str(waiting.id)],
    ), "the killed run's slot, and only that one"
    assert again == [1, 1] and queue == [
        str(waiting.id)
    ], "a second pass gives nothing twice and requeues nothing"
    assert [r.status for r in (killed, cancelled, live, waiting)] == ["failed", "failed", "paused", "queued"]
    assert killed.error == "oce-svc restarted during the run" and killed.finished_at is not None
    assert sorted(e[0] for e in sched.emitted) == sorted([killed.id, cancelled.id])


def test_a_quick_restart_finds_the_lost_runs_on_its_second_look(sched, monkeypatch):
    """SL-10: the killed process's lease lives LEASE_S more, so the look at start sees nothing lost."""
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
        await asyncio.sleep(0.15)
        later = run.status, await counts(sched)
        await scheduler.stop()
        return at_start, tasks, later

    at_start, tasks, later = asyncio.run(go())
    assert (
        at_start == "running" and later == ("failed", [0, 0]) and sched.emitted[0][::2] == (run.id, "failed")
    )
    assert tasks == scheduler.workers() + 1 and scheduler._tasks == []


def test_one_workspace_s_runs_can_never_hold_every_worker(monkeypatch):
    """SL-8: a run that waits for an OCE Agent slot keeps its worker; other workspaces still get one."""
    s = scheduler.settings()
    monkeypatch.setattr(s, "oce_workers", 4)
    monkeypatch.setattr(s, "max_runs_per_workspace", 4)
    assert scheduler.workers() == 5
    monkeypatch.setattr(s, "oce_workers", 8)
    assert scheduler.workers() == 8
