"""Run events (R35, R55): one ordered stream per run.

`emit` gives every event a per-run `seq`, writes it to the Redis stream (live, read by SSE with XREAD BLOCK) and
to `oce.run_events` (durable). Text deltas are many and small: they go to Redis only, and the full text is stored
once when the message completes (`message` event). Every payload is redacted first. Events tell what Postgres already
holds, so they are best effort: while Redis is away the work goes on without them.

`follow` reads the stream of a run or a task group to its end. The end is what Postgres says (the status), not the
last event: a reader may come back after it, another event may come after it, and it may never have been sent.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from ..config import settings
from ..db import Session
from ..models import ACTIVE, Run, RunEvent, Task, TaskGroup
from ..models.control import GROUP_DONE
from .redact import Redactor
from .redis import STREAM_DONE_S, STREAM_MAXLEN, STREAM_TTL_S, k, redis, streams

log = logging.getLogger("oce.events")
LIVE_ONLY = {"delta", "command.output", "reasoning.delta", "diff", "usage"}
TERMINAL = {
    "run.finished",
    "group.finished",
}  # group.finished: a task group (R91), its id in place of a run's
LATE_S = 10  # an end that was not told this long after it happened never will be: its process died in between
_open = 0  # event streams of this process


class TooManyStreams(RuntimeError):
    def __init__(self, limit: int):
        super().__init__(
            f"this instance has {limit} open event streams: close one, or read the status instead"
        )
        self.limit = limit


def enter() -> None:
    """Take a place among the open event streams; `leave` gives it back."""
    global _open
    if _open >= (limit := settings().oce_max_streams):
        raise TooManyStreams(limit)
    _open += 1


def leave() -> None:
    global _open
    _open -= 1


class Emitter:
    def __init__(self, run_id: uuid.UUID, redactor: Redactor):
        self.run_id = run_id
        self.redactor = redactor
        self.last: int | None = None  # the highest number so far, live-only events too

    async def __call__(self, type_: str, data: dict[str, Any] | None = None) -> bool:
        """False: Redis is away, and the event was not sent."""
        seq = await emit(self.run_id, type_, data or {}, self.redactor, self.last)
        if seq is not None:
            self.last = max(seq, self.last or 0)
        return seq is not None


async def _next(source: uuid.UUID, last: int | None) -> int:
    """The next number of a run or a task group, always above `last` (None: the highest one in Postgres): Redis may
    have lost its data, and then counts from 1 again. Readers skip a number they had, and Postgres refuses it.
    """
    if last is None:
        async with Session() as db:
            q = select(func.max(RunEvent.seq)).where(RunEvent.run_id == source)
            last = await db.scalar(q) or 0
    key = k("run", source, "seq")
    seq = await redis().incr(key)
    return seq if seq > last else await redis().incrby(key, last)


async def emit(run_id: uuid.UUID, type_: str, data: dict, redactor: Redactor | None = None,
               last: int | None = None) -> int | None:  # fmt: skip
    """The event's number (`last`: the one before it). None: Redis is away, and it was not sent."""
    data = (redactor or Redactor()).value(data)
    r, key = redis(), k("run", run_id, "events")
    try:
        seq = await _next(run_id, last)
        await r.xadd(key, {"seq": seq, "type": type_, "data": json.dumps(data, default=str)},
                     maxlen=STREAM_MAXLEN, approximate=True)  # fmt: skip
        if type_ in TERMINAL:
            await r.expire(key, STREAM_DONE_S)
            await r.expire(k("run", run_id, "seq"), STREAM_TTL_S)
        elif seq % 100 == 1:  # a run whose end is never told does not stay for good
            await r.expire(key, STREAM_TTL_S)
    except Exception as e:  # noqa: BLE001  (whatever comes next must still happen)
        log.warning("%s: event %s was not sent: %s", run_id, type_, type(e).__name__)
        return None
    if type_ not in LIVE_ONLY:
        try:
            async with Session() as db:
                db.add(RunEvent(run_id=run_id, seq=seq, type=type_, data=data))
                await db.commit()
        except Exception:  # noqa: BLE001  (Redis still has it; the run must not die on a DB hiccup)
            log.exception("run %s: could not store event %s", run_id, type_)
    return seq


async def reopen(source: uuid.UUID) -> None:
    """A task group goes on after its end (a retry): its stream must not expire any more."""
    for part in ("seq", "events"):
        await redis().persist(k("run", source, part))


def frame(seq: int, type_: str, data: Any) -> dict:
    return {"seq": int(seq), "type": type_, "data": data}


async def since(run_id: uuid.UUID, after: int) -> list[dict]:
    """Events with seq > after: Redis first (complete while it lives), else Postgres (no deltas)."""
    r = redis()
    rows = await r.xrange(k("run", run_id, "events"), count=STREAM_MAXLEN)
    if rows and int(rows[0][1]["seq"]) <= after + 1:
        return [_parse(f) for _, f in rows if int(f["seq"]) > after]
    async with Session() as db:
        q = select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after).order_by(RunEvent.seq)
        db_rows = [frame(e.seq, e.type, e.data) for e in (await db.execute(q)).scalars()]
    last = db_rows[-1]["seq"] if db_rows else after
    return db_rows + [_parse(f) for _, f in rows if int(f["seq"]) > last]


async def _end(source: uuid.UUID) -> tuple[datetime, str, dict] | None:
    """(when, the last event's type, its data) of a run or a task group that is over; None while it goes on."""
    async with Session() as db:
        if run := await db.get(Run, source):
            if run.status in ACTIVE:
                return None
            result = {key: v for key, v in (run.result or {}).items() if key != "patch"}
            data = {
                "status": run.status,
                "error": run.error,
                "output": (run.output or "")[:20_000],
                "result": result,
            }
            return run.finished_at or run.created_at, "run.finished", data  # fmt: skip
        g = await db.get(TaskGroup, source)
        if g is None or g.status not in GROUP_DONE:
            return None
        q = select(Task.status, func.count()).where(Task.group_id == source).group_by(Task.status)
        counts = {status: n for status, n in (await db.execute(q)).all()}
        return g.finished_at or g.created_at, "group.finished", {"status": g.status, "counts": counts}


async def _over(source: uuid.UUID, after: int) -> bool:
    """Has a reader that saw everything up to `after` seen the end? An end that was never told (the process died
    between the commit and the event) is told now, to all readers."""
    if (end := await _end(source)) is None:
        return False
    at, type_, data = end
    # a task group that was opened again has an older end, which does not count (2 s: two clocks)
    q = select(func.max(RunEvent.seq)).where(RunEvent.run_id == source, RunEvent.type == type_,
                                             RunEvent.created_at > at - timedelta(seconds=2))  # fmt: skip
    async with Session() as db:
        told = await db.scalar(q)
    if told is not None:
        return told <= after
    late = datetime.now(UTC) - at > timedelta(seconds=LATE_S)
    if late and await redis().set(k("run", source, "late-end"), "1", nx=True, ex=60):
        await emit(source, type_, data)
    return False


async def follow(run_id: uuid.UUID, after: int, block_ms: int = 15000) -> AsyncIterator[dict | None]:
    """Catch-up, then live, until the end. Yields None as a keep-alive when nothing came within `block_ms`."""
    last_id = "0-0"
    for ev in await since(run_id, after):
        after = ev["seq"]
        yield ev
    key = k("run", run_id, "events")
    while not await _over(run_id, after):
        while got := await streams().xread({key: last_id}, block=block_ms, count=200):
            for xid, f in got[0][1]:
                last_id, ev = xid, _parse(f)
                if ev["seq"] <= after:
                    continue
                after = ev["seq"]
                yield ev
                if ev["type"] in TERMINAL:
                    return
        yield None


def _parse(f: dict) -> dict:
    return frame(int(f["seq"]), f["type"], json.loads(f.get("data") or "{}"))
