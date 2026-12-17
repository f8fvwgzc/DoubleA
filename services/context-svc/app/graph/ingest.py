"""Apply work-svc events to the graph (R27): batches, catch-up by sync_id, full rebuild.

One writer at a time (asyncio.Lock): events, catch-up and rebuild never interleave.
The sync position lives in Neo4j: (:DxSync {id: "work-svc", last}). It only moves over contiguous
events, so every event with `sync_id <= last` was applied: a replay of the same event id (a retried push,
or later an outbox redelivery, R50) is skipped. A push that leaves a gap is not applied; catch-up pulls
from `last` in order instead. Backfill rows (`upsert`, sync_id 0) are snapshots and always apply.
"""

import asyncio
import logging
from typing import Any

from ..config import section
from ..ontology.model import OntologyError
from ..utils import work
from . import db, mapping, refs, writer
lazy from ..code import indexer
lazy from ..docs import worker as docs
lazy from ..embed import store as embed_store
lazy from ..embed import worker as embedder
lazy from ..repos import jobs, snapshot

log = logging.getLogger("ingest")
_lock = asyncio.Lock()
state: dict[str, Any] = {"rebuild": None, "catch_up": None, "errors": 0}


async def last_sync_id() -> int:
    rows = await db.read("MATCH (s:DxSync {id: 'work-svc'}) RETURN s.last AS last")
    return int(rows[0]["last"] or 0) if rows else 0


async def _advance(to: int) -> None:
    await db.write(
        "MERGE (s:DxSync {id: 'work-svc'}) "
        "SET s.last = CASE WHEN coalesce(s.last, 0) < $to THEN $to ELSE s.last END",
        to=to,
    )


async def _old(ev: dict) -> dict:
    of = mapping.old_fields(ev)
    if not of:
        return {}
    label, nid, fields = of  # labels and fields come from the ontology
    proj = ", ".join(f".{f}" for f in fields)
    rows = await db.read(f"MATCH (n:{label} {{id: $id}}) RETURN n {{{proj}}} AS o", id=nid)
    return rows[0]["o"] if rows else {}


async def apply(events: list[dict]) -> dict:
    """Map and write a batch. Bad events are reported, the rest still apply."""
    async with _lock:
        return await _apply(events)


def _sid(ev: dict) -> int:
    return int(ev.get("sync_id") or 0)


def fresh(events: list[dict], last: int) -> list[dict]:
    """Events not applied yet, once each, in sync_id order (snapshots keep their order)."""
    seen: set[int] = set()
    out = []
    for ev in sorted(events, key=_sid):
        sid = _sid(ev)
        if sid and (sid <= last or sid in seen):
            continue
        seen.add(sid)
        out.append(ev)
    return out


async def _apply(events: list[dict]) -> dict:
    ops: list = []
    extra: list = []
    errors = []
    given, events = len(events), fresh(events, await last_sync_id())
    mapped = []
    for ev in events:
        try:
            o, texts = mapping.ops_for(ev, await _old(ev))
        except (OntologyError, KeyError, ValueError, TypeError) as e:
            errors.append({"sync_id": ev.get("sync_id"), "entity": ev.get("entity"), "error": str(e)})
            continue
        mapped.append(ev)
        ops += o
        for t in texts:
            extra += refs.statements(*t)
    extra += embed_store.dirty_statements(ops)  # same transaction: text may have changed
    counters = await writer.run(ops, extra)
    await _repository_jobs(mapped)  # a refused event starts no indexing
    for ws in {ev.get("ws") for ev in events}:
        embedder.kick(ws)
    for ws in {ev.get("ws") for ev in mapped if ev.get("entity") == "attachment"}:
        docs.kick(ws)  # new uploads → Documents (R77)
    top = max((int(e.get("sync_id") or 0) for e in events), default=0)
    if top:
        await _advance(top)
    state["errors"] += len(errors)
    for e in errors:
        log.warning("event refused: %s", e)
    return {"events": len(events), "skipped": given - len(events), "ops": len(ops), "counters": counters,
            "errors": errors}  # fmt: skip


async def _repository_jobs(events: list[dict]) -> None:
    """A connected repository or a sync request starts indexing; a removed one drops its code graph.
    Linking a repository to a project (R76: `changes.project_linked/unlinked`) or a status echo only updates
    the graph (RepositoryOfProject comes from `data.project_ids`)."""
    for ev in events:
        if ev.get("entity") != "repository":
            continue
        if ev["action"] == "deleted":
            jobs.forget(str(ev["id"]))  # a queued or running job must not write it back
            await indexer.remove(str(ev["id"]))
            snapshot.drop(str(ev["id"]))
        elif ev.get("data") and (
            ev["action"] == "created" or (ev.get("changes") or {}).get("sync_requested")
        ):
            jobs.enqueue(ev["data"])


async def ingest(events: list[dict]) -> dict:
    """Entry point for work-svc pushes. A gap before this batch defers it to a catch-up, which pulls
    the missing events and this batch in order (applying it now would move `last` past the gap)."""
    last = await last_sync_id()
    first = min((_sid(e) for e in events if _sid(e) > last), default=0)
    if first and last and first > last + 1:
        start_catch_up()
        return {"events": 0, "deferred": len(events), "gap": [last + 1, first - 1]}
    return await apply(events)


async def catch_up() -> int:
    """Pull every event after our position from work-svc (`sync.events`)."""
    page, total = int(section("sync").get("page") or 500), 0
    while True:
        since = await last_sync_id()
        res = await work.call("sync.events", {"since": since, "limit": page})
        evs = res.get("events") or []
        if not evs:
            return total
        await apply(evs)
        total += len(evs)
        if len(evs) < page:
            return total


def start_catch_up() -> None:
    t = state.get("catch_up")
    if t and not t.done():
        return
    state["catch_up"] = asyncio.create_task(_safe(catch_up(), "catch-up"))


async def rebuild(workspace_id: str | None = None) -> dict:
    """Backfill from Postgres (`sync.export`), then catch up. Safe to run again."""
    s = section("sync")
    page, counts = int(s.get("page") or 500), {}
    head = int((await work.call("sync.head", {})).get("sync_id") or 0)
    for kind in s.get("backfill_order") or []:
        after, n = None, 0
        while True:
            res = await work.call(
                "sync.export", {"kind": kind, "after": after, "limit": page, "workspace_id": workspace_id}
            )
            rows = res.get("events") or []
            if rows:
                await apply(rows)
                n += len(rows)
            after = res.get("next")
            if not after:
                break
        counts[kind] = n
    await _advance(head)
    caught = await catch_up()
    log.info("rebuild done: %s, then %d events caught up", counts, caught)
    return {"exported": counts, "head": head, "caught_up": caught}


def start_rebuild(workspace_id: str | None = None) -> bool:
    t = state.get("rebuild")
    if t and not t.done():
        return False
    state["rebuild"] = asyncio.create_task(_safe(rebuild(workspace_id), "rebuild"))
    return True


async def _safe(coro, what: str):
    try:
        return await coro
    except Exception as e:  # noqa: BLE001  (a background job logs; the next run retries)
        log.warning("%s failed: %s", what, e)
        return None


async def loop() -> None:
    """Background safety net: catch up every `sync.catch_up_every_s`."""
    every = float(section("sync").get("catch_up_every_s") or 30)
    while True:
        await asyncio.sleep(every)
        await _safe(catch_up(), "catch-up")
