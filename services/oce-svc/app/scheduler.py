"""Run scheduler (R54): a Redis queue, N workers per oce-svc instance, concurrency slots, leases, recovery.

- Queue: `oce:queue` (FIFO) + `oce:queued` (dedupe). Postgres `runs.status = queued` is the source of truth;
  on startup every queued run is put back on the queue.
- Slots: at most `MAX_RUNS_PER_WORKSPACE` running runs per workspace and the harness `max_concurrent` per agent per
  workspace (atomic Lua in utils/redis.py). A run that cannot get a slot goes to the back of the queue. The
  counters live `timeout_s + 900` s and the run's heartbeat pushes that out, so a run held for a person keeps
  its slot. `oce:slot:<id>` says that the run holds one: whoever deletes it (the worker when the run ends, or
  `recover` for a lost run) gives the slot back, so it is given back exactly once.
- Leases: `oce:lease:<id>` (30 s, heartbeat 10 s) names the instance running it, written before the run starts.
  A run whose lease is gone after a crash is marked failed at the next startup, and once more LEASE_S + BEAT_S
  later (a quick restart finds the dead process's leases still alive); control messages to it reach nobody.
- Workers: OCE_WORKERS, but at least MAX_RUNS_PER_WORKSPACE + 1. A run that waits for an OCE Agent slot keeps its
  worker for up to OCE_DEPLOY_WAIT_S, so the runs of one workspace alone can never take every worker.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from .config import settings
from .db import Session
from .models import HarnessProfile, Run
from .utils.events import emit
from .utils.redis import give_slot, k, redis, slot_keys, take_slot

log = logging.getLogger("oce.scheduler")
LEASE_S, BEAT_S = 30, 10
STOP_WAIT_S = 20  # how long a stop waits for the cancelled workers to clean up
_tasks: list[asyncio.Task] = []
_stop = asyncio.Event()


async def enqueue(run_id: uuid.UUID | str) -> None:
    r = redis()
    if await r.sadd(k("queued"), str(run_id)):
        await r.rpush(k("queue"), str(run_id))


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


async def _take(run_id: str) -> tuple[Run | None, bool, int]:
    """The queued run, whether it got its slot, and how long the slot counters live without a heartbeat."""
    async with Session() as db:
        run = await db.get(Run, uuid.UUID(run_id))
        if run is None or run.status != "queued":
            return None, False, 0
        h = await db.get(HarnessProfile, run.harness_key)
    limit = h.max_concurrent if h else 1
    ttl = (h.timeout_s if h else 600) + 900
    ok = await take_slot(str(run.workspace_id), run.agent_key, settings().max_runs_per_workspace, limit, ttl)
    if ok:
        await redis().set(k("slot", run_id), "1", ex=ttl)
    return run, ok, ttl


async def _give(run_id: object, ws: str, agent_key: str) -> None:
    """Give the run's slot back, once: only the caller that removes the run's slot mark does it."""
    if await redis().delete(k("slot", run_id)):
        await give_slot(ws, agent_key)


async def worker(n: int) -> None:
    from .features.execute import execute  # lazy: runners pull in httpx etc.

    r = redis()
    while not _stop.is_set():
        try:
            got = await r.blpop([k("queue")], timeout=5)
            if not got:
                continue
            run_id = got[1]
            await r.srem(k("queued"), run_id)
            run, ok, ttl = await _take(run_id)
            if run is None:
                continue
            if not ok:  # limits reached: back of the queue
                await enqueue(run_id)
                await asyncio.sleep(0.5)
                continue
            ws, beat = str(run.workspace_id), None
            try:
                # the lease first: `recover` never takes a run that a worker has just started for a lost one
                await r.set(k("lease", run_id), settings().instance, ex=LEASE_S)
                beat = asyncio.create_task(_heartbeat(run_id, ws, run.agent_key, ttl))
                await execute(run.id)
            finally:
                if beat is not None:
                    beat.cancel()
                await r.delete(k("lease", run_id))
                await _give(run_id, ws, run.agent_key)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001  (a worker never dies)
            log.exception("worker %d", n)
            await asyncio.sleep(1)


async def recover(requeue: bool = True) -> None:
    """After a restart: requeue queued runs (`requeue`); fail active runs nobody holds a lease for, and give back
    the slot of each one that still holds it (its process was killed before it could)."""
    r = redis()
    async with Session() as db:
        rows = list(
            (
                await db.execute(
                    select(Run).where(Run.status.in_(("queued", "running", "waiting", "paused")))
                )
            ).scalars()
        )
        lost, slots = [], []
        for run in rows:
            if run.status == "queued":
                if requeue:
                    await enqueue(run.id)
            elif not await r.exists(k("lease", run.id)):
                run.status, run.error, run.finished_at = (
                    "failed",
                    "oce-svc restarted during the run",
                    datetime.now(UTC),
                )
                lost.append(run.id)
                slots.append((run.id, str(run.workspace_id), run.agent_key))
        await db.commit()
    for rid, ws, agent_key in slots:
        await _give(rid, ws, agent_key)
    for rid in lost:
        await emit(rid, "run.finished", {"status": "failed", "error": "oce-svc restarted during the run"})
    if rows:
        log.info("recover: %d active runs, %d failed as lost", len(rows), len(lost))


async def _recover_again() -> None:
    """A process that was killed leaves its leases alive for LEASE_S, so a quick restart finds nothing lost at
    start. Look once more when those leases are gone (the runs of this process renew theirs meanwhile)."""
    await asyncio.sleep(LEASE_S + BEAT_S)
    try:
        await recover(requeue=False)
    except Exception as e:  # noqa: BLE001  (Postgres or Redis down: the next start recovers)
        log.warning("late recover: %s", type(e).__name__)


def workers() -> int:
    """How many workers this instance runs: OCE_WORKERS, but more than one workspace's runs can hold."""
    s = settings()
    return max(s.oce_workers, s.max_runs_per_workspace + 1)


async def start() -> None:
    _stop.clear()
    await recover()
    _tasks.extend(asyncio.create_task(worker(i)) for i in range(workers()))
    _tasks.append(asyncio.create_task(_recover_again()))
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
