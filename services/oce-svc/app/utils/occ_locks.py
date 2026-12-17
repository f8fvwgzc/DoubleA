"""Redis locks and run leases for the OCE sync and the agent slots (R90, docs/oce.md).

- `lock`: one holder at a time across oce-svc processes. The holder has its own token: while it works the TTL is
  renewed, and only the holder's token releases the lock. A holder that lost it (Redis flushed, the process
  stood still longer than the TTL) is told through `Held.lost`, and its next write check stops the work.
- Run leases: the zset `oce:occ:busy:<agent_id>` (lease → expiry) says which runs are in flight on an Agent. No
  stop, LRU stop or redeploy starts while it has members. A lease lives LEASE_TTL_S and this process renews it
  every LEASE_RENEW_S until `unhold`, so the leases of a process that died are gone after LEASE_TTL_S and never
  block the slots for hours. A lease that Redis lost under a live run (Redis restarted, the machine slept
  longer than the TTL) is written again at the next renewal.
"""

import asyncio
import logging
import time
import uuid
from contextlib import asynccontextmanager, suppress

from .redis import k, redis

log = logging.getLogger("oce.occ_locks")
LEASE_TTL_S = 90.0  # a run's busy mark; kept alive by its process, gone this long after the process died
LEASE_RENEW_S = 30.0
_leases: dict[tuple[str, str], asyncio.Task] = {}  # (agent_id, lease) → this process's renewal


class Busy(Exception):
    """A Redis lock stayed taken, or the holder lost it."""


class Held:
    """A lock this task holds. `lost` turns True when the stored token is no longer ours."""

    def __init__(self, key: str, token: str):
        self.key, self.token, self.lost = key, token, False


async def _renew(held: Held, ttl_s: float) -> None:
    """Every ttl/3: push the TTL out while the stored token is still ours; else mark the lock lost and stop."""
    while True:
        await asyncio.sleep(ttl_s / 3)
        try:
            if await redis().get(held.key) != held.token:
                held.lost = True
                log.warning("lock %s was lost while held", held.key)
                return
            await redis().pexpire(held.key, int(ttl_s * 1000))
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (Redis down: the next round tells whether it is still ours)
            log.warning("lock %s not renewed: %s", held.key, type(e).__name__)


@asynccontextmanager
async def lock(key: str, wait_s: float, ttl_s: float):
    """A Redis lock (SET NX PX) across oce-svc processes → the `Held`; Busy when still taken after `wait_s`.
    Renewed while held, so work longer than `ttl_s` keeps it; released only by its own token."""
    r, held = redis(), Held(key, uuid.uuid4().hex)
    deadline = time.monotonic() + wait_s
    while not await r.set(key, held.token, nx=True, px=int(ttl_s * 1000)):
        if time.monotonic() >= deadline:
            raise Busy(key)
        await asyncio.sleep(0.1)
    renewal = asyncio.create_task(_renew(held, ttl_s))
    try:
        yield held
    finally:
        renewal.cancel()
        with suppress(Exception):  # Redis down: the TTL ends the lock
            if await r.get(key) == held.token:  # never another holder's lock
                await r.delete(key)


# ---- runs in flight ----
def _busy(agent_id: str) -> str:
    return k("occ", "busy", agent_id)


async def in_flight(agent_id: str) -> int:
    """Runs in flight on this Agent (expired leases dropped first)."""
    r = redis()
    await r.zremrangebyscore(_busy(agent_id), "-inf", time.time())
    return int(await r.zcard(_busy(agent_id)))


async def _beat(agent_id: str, lease: str) -> None:
    """Keep one lease alive, and put it back when Redis lost it while its run lives. A lease that was released
    is never put back: `unhold` takes this task out of `_leases` before it removes the lease."""
    while True:
        await asyncio.sleep(LEASE_RENEW_S)
        try:
            if _leases.get((agent_id, lease)) is not asyncio.current_task():
                return
            await redis().zadd(_busy(agent_id), {lease: time.time() + LEASE_TTL_S})
            await redis().expire(_busy(agent_id), int(LEASE_TTL_S) + 1)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (Redis down: try again next round)
            log.warning("lease on %s not renewed: %s", agent_id, type(e).__name__)


async def hold(agent_id: str, lease: str) -> None:
    """Mark a run in flight on the Agent and keep the mark alive until `unhold`."""
    await redis().zadd(_busy(agent_id), {lease: time.time() + LEASE_TTL_S})
    await redis().expire(_busy(agent_id), int(LEASE_TTL_S) + 1)
    old = _leases.pop((agent_id, lease), None)
    if old is not None:
        old.cancel()
    _leases[(agent_id, lease)] = asyncio.create_task(_beat(agent_id, lease))


async def unhold(agent_id: str, lease: str) -> None:
    t = _leases.pop((agent_id, lease), None)
    if t is not None:
        t.cancel()
    await redis().zrem(_busy(agent_id), lease)


async def drop_leases() -> None:
    """Lifespan stop: end every lease this process holds (runs cancelled at shutdown never reach `unhold`)."""
    for agent_id, lease in list(_leases):
        try:
            await unhold(agent_id, lease)
        except Exception as e:  # noqa: BLE001  (Redis down: it expires after LEASE_TTL_S)
            log.warning("lease on %s not ended: %s", agent_id, type(e).__name__)
