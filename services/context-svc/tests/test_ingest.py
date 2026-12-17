"""R27 / R50: replays of an event id are skipped; a gap defers the push to an in-order catch-up."""

import asyncio

from app.graph import ingest


def e(sid, entity="issue"):
    return {"sync_id": sid, "ws": "w", "actor": "u", "entity": entity, "id": f"i{sid}", "action": "updated"}


def test_fresh_skips_applied_and_duplicate_event_ids():
    out = ingest.fresh([e(7), e(5), e(6), e(7), e(0), e(4)], last=5)
    assert [x["sync_id"] for x in out] == [0, 6, 7]  # 4 and 5 applied already, 7 once


def _patch(monkeypatch, last):
    calls = {"applied": [], "catch_up": 0}

    async def last_sync_id():
        return last

    async def apply(evs):
        calls["applied"].append([x["sync_id"] for x in evs])
        return {"events": len(evs)}

    monkeypatch.setattr(ingest, "last_sync_id", last_sync_id)
    monkeypatch.setattr(ingest, "apply", apply)
    monkeypatch.setattr(
        ingest, "start_catch_up", lambda: calls.__setitem__("catch_up", calls["catch_up"] + 1)
    )
    return calls


def test_gap_defers_the_batch_to_catch_up(monkeypatch):
    calls = _patch(monkeypatch, last=5)
    out = asyncio.run(ingest.ingest([e(8), e(9)]))
    assert out["deferred"] == 2 and out["gap"] == [6, 7]
    assert calls == {"applied": [], "catch_up": 1}  # `last` stays 5, so catch-up pulls 6..9 in order


def test_contiguous_or_replayed_batch_applies(monkeypatch):
    calls = _patch(monkeypatch, last=5)
    asyncio.run(ingest.ingest([e(5), e(6)]))  # 5 is a replay, 6 is next
    asyncio.run(ingest.ingest([e(3)]))  # only a replay: no gap
    assert calls["applied"] == [[5, 6], [3]] and calls["catch_up"] == 0


def _repo_ev(action, changes=None, status="pending", sid=0):
    data = None if action == "deleted" else {"id": "r-1", "workspace_id": "w", "provider": "github",
                                            "full_name": "acme/api", "status": status, "project_ids": ["p-1"]}  # fmt: skip
    return {"sync_id": sid, "ws": "w", "actor": "u", "entity": "repository", "id": "r-1", "action": action,
            "changes": changes or {}, "data": data}  # fmt: skip


def _spy_jobs(monkeypatch):
    from app.code import indexer
    from app.repos import jobs, snapshot

    seen = {"queued": [], "removed": [], "dropped": [], "forgotten": []}

    async def remove(rid):
        seen["removed"].append(rid)

    monkeypatch.setattr(jobs, "enqueue", lambda d: seen["queued"].append(d["id"]))
    monkeypatch.setattr(jobs, "forget", lambda rid: seen["forgotten"].append(rid))
    monkeypatch.setattr(indexer, "remove", remove)
    monkeypatch.setattr(snapshot, "drop", lambda rid: seen["dropped"].append(rid))
    return seen


def test_repository_events_index_only_when_connected_or_asked(monkeypatch):
    seen = _spy_jobs(monkeypatch)
    asyncio.run(ingest._repository_jobs([
        _repo_ev("created"),                                     # connected → index
        _repo_ev("updated", {"sync_requested": True}),           # "Sync" → index
        _repo_ev("updated", {"project_linked": "p-2"}),          # R76 link: graph only
        _repo_ev("updated", {"status": "ready"}, "ready"),       # status echo from repositories.status
        _repo_ev("upsert"),                                      # backfill snapshot
        e(9, "issue"),
    ]))  # fmt: skip
    assert seen["queued"] == ["r-1", "r-1"]
    asyncio.run(ingest._repository_jobs([_repo_ev("deleted")]))
    assert seen["removed"] == ["r-1"] and seen["dropped"] == ["r-1"] and seen["forgotten"] == ["r-1"]


def test_a_refused_repository_event_starts_no_indexing(monkeypatch):
    seen = _spy_jobs(monkeypatch)

    async def zero():
        return 0

    async def nothing(*a, **kw):
        return {}

    monkeypatch.setattr(ingest, "last_sync_id", zero)
    monkeypatch.setattr(ingest, "_old", nothing)
    monkeypatch.setattr(ingest, "_advance", nothing)
    monkeypatch.setattr(ingest.writer, "run", nothing)
    bad = _repo_ev("created", status="exploded")  # not in enum(pending, indexing, ready, error)
    out = asyncio.run(ingest._apply([bad]))
    assert out["errors"] and seen["queued"] == []
    asyncio.run(ingest._apply([_repo_ev("created")]))
    assert seen["queued"] == ["r-1"]
