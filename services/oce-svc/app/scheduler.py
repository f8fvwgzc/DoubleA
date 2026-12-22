"""Run scheduler (R54): a Redis queue, N workers per oce-svc instance, concurrency slots, leases, recovery.

- Queue: `oce:queue` (FIFO). Postgres `runs.status = queued` is the source of truth, and the lists in Redis say
  which of those runs wait: one that is in none of them is put back, at startup and by `watch`.
- Slots: at most `MAX_RUNS_PER_WORKSPACE` running runs per workspace (a control namespace: its `max_running_runs`)
  and the harness `max_concurrent` per agent per workspace (atomic Lua in utils/redis.py). A run that cannot get a
  slot is parked beside the queue and costs nothing there; a slot that is given back wakes the next one that its
  own limit lets start. The counters live `timeout_s + 900` s and the run's heartbeat pushes that out, so a run held
  for a person keeps its slot. `oce:slot:<id>` says that the run holds one: whoever deletes it (the worker when the
  run ends, `recover` for a lost run, or `watch` for one that ended while Redis was away) gives the slot back,
  exactly once.
- Leases: `oce:lease:<id>` (30 s, heartbeat 10 s) names the instance running it, written together with the slot.
  A run without a lease at two looks, LEASE_S + BEAT_S apart, is marked failed. One look is not enough: after Redis
  was away the leases of an instance that lives are gone too, until its next heartbeat. Control messages to a lost
  run reach nobody.
- Workers: OCE_WORKERS, but more than the runs of one workspace, or of one control namespace at the default limit,
  can hold. A run that waits for an OCE Agent slot keeps its worker for up to OCE_DEPLOY_WAIT_S, a paused one for an
  hour, so a control namespace never holds the last worker, whatever its limit is.
"""

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select, update

from .config import settings
from .db import Session
from .models import ACTIVE, Approval, HarnessProfile, Run, Space
from .utils import redis as queue
from .utils import spaces
from .utils.events import emit
from .utils.redis import k, redis, slot_keys
lazy from .features import notices
lazy from .runners import sandbox

log = logging.getLogger("oce.scheduler")
LEASE_S, BEAT_S = 30, 10
WATCH_S = 60
STOP_WAIT_S = 20  # how long a stop waits for the cancelled workers to clean up
HELD = ("running", "waiting", "paused")  # a worker has the run
LOST = "oce-svc restarted during the run"
_tasks: list[asyncio.Task] = []
_stop = asyncio.Event()


async def enqueue(run: Run) -> None:
    await queue.enqueue(run.id, run.workspace_id, run.agent_key)


async def _heartbeat(run_id: str, ws: str, agent_key: str, ttl: int) -> None:
    """While the run lives: renew its lease, and keep its slot counters and its slot mark from expiring under it
    (a run held for a person may live longer than `ttl`)."""
    r = redis()
    while True:
        try:
            await r.set(k("lease", run_id), settings().instance, ex=LEASE_S)
            for key in (*slot_keys(ws, agent_key), k("slot", run_id)):
                await r.expire(key, ttl)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (Redis down: try again next beat)
            log.warning("heartbeat of %s: %s", run_id, type(e).__name__)
        await asyncio.sleep(BEAT_S)


async def _take(run_id: str) -> tuple[Run, int] | None:
    """The run and how long its slot counters live without a heartbeat. None: it does not start now, because it is
    not queued any more or was parked."""
    async with Session() as db:
        run = await db.get(Run, uuid.UUID(run_id))
        h = await db.get(HarnessProfile, run.harness_key) if run else None
    if run is None:
        return None
    if run.status != "queued":
        await queue.wake(run.workspace_id, run.agent_key)
        return None
    limit = h.max_concurrent if h else 1
    ttl = (h.timeout_s if h else 600) + 900
    space = await spaces.get(run.workspace_id)  # a control namespace (R91) has its own limit
    most = settings().max_runs_per_workspace
    if space:
        most = min(spaces.limits(space)["max_running_runs"], workers() - 1)
    took = await queue.take_slot(
        run_id, run.workspace_id, run.agent_key, age=run.created_at.timestamp(), ws_limit=most, agent_limit=limit,
        ttl_s=ttl, holder=settings().instance, lease_s=LEASE_S)  # fmt: skip
    return (run, ttl) if took == 1 else None


async def _work(run: Run, ttl: int) -> None:
    """Execute a run that has its slot and its lease."""
    from .features.execute import execute  # lazy: runners pull in httpx etc.

    rid, ws = str(run.id), str(run.workspace_id)
    beat = asyncio.create_task(_heartbeat(rid, ws, run.agent_key, ttl))
    try:
        await execute(run.id)
    finally:
        beat.cancel()
        with contextlib.suppress(Exception):  # it ends by itself
            await redis().delete(k("lease", rid))
        await queue.give_slot(rid, ws, run.agent_key)


async def worker(n: int) -> None:
    r = redis()
    while not _stop.is_set():
        try:
            got = await r.blpop([k("queue")], timeout=5)
            if not got:
                continue
            try:
                taken = await _take(got[1])
            except Exception:  # Postgres is away: nobody looked at the run yet
                await r.rpush(k("queue"), got[1])
                raise
            if taken:
                await _work(*taken)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001  (a worker never dies)
            log.exception("worker %d", n)
            await asyncio.sleep(1)


async def _close_box(run: Run) -> None:
    """Remove the sandbox of a lost run: a command that goes on there would write into the next attempt's checkout."""
    if run.runner != "codex":
        return
    try:
        await sandbox.box(str(run.id), settings().runs_dir / str(run.id), {}, "").close()
    except Exception as e:  # noqa: BLE001  (its own deadline ends it)
        log.warning("sandbox of lost run %s: %s", run.id, type(e).__name__)


async def _mark_lost(run_id: uuid.UUID) -> bool:
    """False: the run ended in this moment, and its own worker wrote how."""
    async with Session() as db:
        res = await db.execute(
            update(Run).where(Run.id == run_id, Run.status.in_(HELD))
            .values(status="failed", error=LOST, finished_at=datetime.now(UTC))
        )  # fmt: skip
        if res.rowcount:
            await db.execute(update(Approval).where(Approval.run_id == run_id, Approval.status == "pending")
                             .values(status="expired"))  # fmt: skip
            await notices.run_ended(db, run_id)
        await db.commit()
        return bool(res.rowcount)


async def recover(requeue: bool = True, fail: bool = True, only: set[uuid.UUID] | None = None) -> None:
    """Requeue queued runs (`requeue`); fail active runs nobody holds a lease for (`fail`), and give back the slot of
    each one that still holds it (its process was killed before it could). `only`: just these runs."""
    r = redis()
    async with Session() as db:
        rows = list((await db.execute(select(Run).where(Run.status.in_(ACTIVE)))).scalars())
    lost = []
    for run in (r_ for r_ in rows if only is None or r_.id in only):
        if run.status == "queued":
            if requeue:
                await enqueue(run)
        elif fail and not await r.exists(k("lease", run.id)):
            lost.append(run)
    await asyncio.gather(*(_close_box(run) for run in lost))
    failed = 0
    for run in lost:
        if await _mark_lost(run.id):
            failed += 1
            await queue.give_slot(run.id, run.workspace_id, run.agent_key)
            await emit(run.id, "run.finished", {"status": "failed", "error": LOST})
    if lost or (rows and only is None):
        log.info("recover: %d active runs, %d failed as lost", len(rows), failed)


async def _odd() -> set[uuid.UUID]:
    """Runs that look lost: queued but in no list of the queue, or running without a lease."""
    r = redis()
    async with Session() as db:
        q = select(Run.id, Run.status, Run.workspace_id, Run.agent_key).where(Run.status.in_(ACTIVE))
        rows = (await db.execute(q)).all()
    return {i for i, status, ws, agent_key in rows
            if not (await queue.is_queued(i, ws, agent_key) if status == "queued" else await r.exists(k("lease", i)))}  # fmt: skip


async def _free_slots() -> None:
    """Give back the slots of runs that are over (Redis was away when they ended) or that a worker took and did not
    start (it died in between)."""
    r, ids = redis(), {}
    async for key in r.scan_iter(match=k("slot", "*"), count=1000):
        ids[uuid.UUID(key.rsplit(":", 1)[1])] = key
    if not ids:
        return
    async with Session() as db:
        q = select(Run.id, Run.workspace_id, Run.agent_key).where(Run.id.in_(ids), Run.status.not_in(HELD))
        rows = (await db.execute(q)).all()
    for run_id, ws, agent_key in rows:
        if not await r.exists(k("lease", run_id)) and await queue.give_slot(run_id, ws, agent_key):
            log.info("run %s: its slot was given back late", run_id)


async def watch() -> None:
    """Another instance can die without a restart (a smaller Deployment), and Redis can lose the queue. A run that
    looks lost twice in a row, WATCH_S apart, is lost: a moment between two steps never looks so twice."""
    before: set[uuid.UUID] = set()
    while True:
        await asyncio.sleep(WATCH_S)
        try:
            await _free_slots()
            await queue.unpark()  # a limit was raised, or a run that was woken got lost
            now = await _odd()
            if twice := now & before:
                await recover(only=twice)
            before = now - twice
        except Exception as e:  # noqa: BLE001  (Postgres or Redis down: look again later)
            log.warning("watch: %s", type(e).__name__)
            before = set()


async def _recover_again(before: set[uuid.UUID]) -> None:
    """Fail the runs that had no lease at start (`before`) and have none now. Then once more: a process that was killed
    leaves its leases alive for LEASE_S, so after a quick restart the look at start finds nothing."""
    for _ in range(2):
        await asyncio.sleep(LEASE_S + BEAT_S)
        try:
            now = await _odd()
            await recover(requeue=False, only=now & before)
            before = now
        except Exception as e:  # noqa: BLE001  (Postgres or Redis down: `watch` looks again)
            log.warning("late recover: %s", type(e).__name__)
            before = set()


def workers() -> int:
    """How many workers this instance runs: OCE_WORKERS, but more than one workspace's runs can hold, or those of one
    control namespace at the default limit. For a higher limit of a namespace set a higher OCE_WORKERS."""
    s = settings()
    return max(s.oce_workers, s.max_runs_per_workspace + 1, spaces.limits(Space())["max_running_runs"] + 1)


async def start() -> None:
    _stop.clear()
    await _free_slots()
    await recover(fail=False)
    seen = await _odd()
    _tasks.extend(asyncio.create_task(worker(i)) for i in range(workers()))
    _tasks.append(asyncio.create_task(_recover_again(seen)))
    _tasks.append(asyncio.create_task(watch()))
    log.info("scheduler: %d workers (OCE_WORKERS=%d)", workers(), settings().oce_workers)


async def stop() -> None:
    """Cancel the workers and wait (STOP_WAIT_S at most) until each one has ended: a cut run then has closed its
    control channel and given back its lease and its slot (the `finally` blocks of execute and worker) before the
    lifespan goes on."""
    _stop.set()
    tasks = list(_tasks)
    _tasks.clear()
    for t in tasks:
        t.cancel()
    if tasks:
        _, late = await asyncio.wait(tasks, timeout=STOP_WAIT_S)
        if late:
            log.warning("scheduler: %d workers did not end in %d s", len(late), STOP_WAIT_S)
