"""Run events (R35, R55): one ordered stream per run.

`emit` gives every event a per-run `seq`, writes it to the Redis stream (live, read by SSE with XREAD BLOCK) and
to `oce.run_events` (durable). Text deltas are many and small: they go to Redis only, and the full text is stored
once when the message completes (`message` event). Every payload is redacted first.
"""

import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from ..db import Session
from ..models import RunEvent
from .redact import Redactor
from .redis import STREAM_MAXLEN, STREAM_TTL_S, k, redis

log = logging.getLogger("oce.events")
LIVE_ONLY = {"delta", "command.output", "reasoning.delta", "diff", "usage"}
TERMINAL = {"run.finished"}


class Emitter:
    def __init__(self, run_id: uuid.UUID, redactor: Redactor):
        self.run_id = run_id
        self.redactor = redactor

    async def __call__(self, type_: str, data: dict[str, Any] | None = None) -> int:
        return await emit(self.run_id, type_, data or {}, self.redactor)


async def emit(run_id: uuid.UUID, type_: str, data: dict, redactor: Redactor | None = None) -> int:
    data = (redactor or Redactor()).value(data)
    r = redis()
    seq = await r.incr(k("run", run_id, "seq"))
    key = k("run", run_id, "events")
    await r.xadd(key, {"seq": seq, "type": type_, "data": json.dumps(data, default=str)},
                 maxlen=STREAM_MAXLEN, approximate=True)  # fmt: skip
    if type_ in TERMINAL:
        await r.expire(key, STREAM_TTL_S)
        await r.expire(k("run", run_id, "seq"), STREAM_TTL_S)
    if type_ not in LIVE_ONLY:
        try:
            async with Session() as db:
                db.add(RunEvent(run_id=run_id, seq=seq, type=type_, data=data))
                await db.commit()
        except Exception:  # noqa: BLE001  (Redis still has it; the run must not die on a DB hiccup)
            log.exception("run %s: could not store event %s", run_id, type_)
    return seq


def frame(seq: int, type_: str, data: Any) -> dict:
    return {"seq": int(seq), "type": type_, "data": data}


async def since(run_id: uuid.UUID, after: int) -> list[dict]:
    """Events with seq > after: Redis first (complete while it lives), else Postgres (no deltas)."""
    r = redis()
    rows = await r.xrange(k("run", run_id, "events"), count=STREAM_MAXLEN)
    if rows and int(rows[0][1]["seq"]) <= after + 1:
        return [_parse(f) for _, f in rows if int(f["seq"]) > after]
    async with Session() as db:
        from sqlalchemy import select

        q = select(RunEvent).where(RunEvent.run_id == run_id, RunEvent.seq > after).order_by(RunEvent.seq)
        db_rows = [frame(e.seq, e.type, e.data) for e in (await db.execute(q)).scalars()]
    last = db_rows[-1]["seq"] if db_rows else after
    return db_rows + [_parse(f) for _, f in rows if int(f["seq"]) > last]


async def follow(run_id: uuid.UUID, after: int, block_ms: int = 15000) -> AsyncIterator[dict | None]:
    """Catch-up, then live. Yields None as a keep-alive when nothing came within `block_ms`."""
    last_id = "0-0"
    for ev in await since(run_id, after):
        after = ev["seq"]
        yield ev
        if ev["type"] in TERMINAL:
            return
    r = redis()
    key = k("run", run_id, "events")
    while True:
        got = await r.xread({key: last_id}, block=block_ms, count=200)
        if not got:
            yield None
            continue
        for _, entries in got:
            for xid, f in entries:
                last_id = xid
                ev = _parse(f)
                if ev["seq"] <= after:
                    continue
                after = ev["seq"]
                yield ev
                if ev["type"] in TERMINAL:
                    return


def _parse(f: dict) -> dict:
    return frame(int(f["seq"]), f["type"], json.loads(f.get("data") or "{}"))
