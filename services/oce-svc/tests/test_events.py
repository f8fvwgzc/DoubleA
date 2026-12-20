"""The numbers of a run's events, and Redis away or empty (app/utils/events.py). No Postgres and no Redis; the streams
on the real ones: tests/control/test_tasks_events.py."""

import asyncio
import uuid

import pytest
from app.utils import events
from app.utils.redact import Redactor
from app.utils.redis import k

from .fake_store import FakeRedis


class Streams(FakeRedis):
    async def incrby(self, key, by):
        self.data[key] = int(self._live(key) or 0) + by
        return self.data[key]

    async def xadd(self, key, fields, **_):
        self._live(key)
        self.data.setdefault(key, []).append((fields["seq"], fields["type"]))


class Stored:
    """The session: the stored events, their numbers unique like in Postgres."""

    def __init__(self):
        self.rows: dict[int, str] = {}

    def __call__(self):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def scalar(self, _query):
        return max(self.rows, default=None)

    def add(self, row) -> None:
        assert row.seq not in self.rows, "duplicate key"
        self.rows[row.seq] = row.type

    async def commit(self) -> None: ...


@pytest.fixture
def stream(monkeypatch):
    """(Redis, Postgres, the emitter of one run)"""
    r, db = Streams(), Stored()
    monkeypatch.setattr(events, "redis", lambda: r)
    monkeypatch.setattr(events, "Session", db)
    return r, db, events.Emitter(uuid.uuid4(), Redactor())


def test_numbers_never_go_back_when_redis_lost_its_data(stream):
    """Readers have seen the deltas too, which Postgres does not know: a lower number would be skipped."""
    r, db, emit = stream

    async def go():
        for kind in ("run.started", "message", "delta", "delta"):
            assert await emit(kind)
        r.data.clear()
        await asyncio.gather(emit("delta"), emit("message"))
        await emit("run.finished")

    asyncio.run(go())
    live = [seq for seq, _ in r.data[k("run", emit.run_id, "events")]]
    assert live == sorted(set(live)) and live[0] > 4
    assert list(db.rows.values()) == ["run.started", "message", "message", "run.finished"]
    assert list(db.rows)[-1] == live[-1]


def test_an_end_told_by_another_process_goes_on_from_the_stored_events(stream):
    r, db, emit = stream
    db.rows = {1: "run.queued", 7: "message"}
    assert asyncio.run(events.emit(emit.run_id, "run.finished", {})) == 8 and db.rows[8] == "run.finished"
    assert asyncio.run(events.emit(emit.run_id, "run.finished", {})) == 9


def test_work_goes_on_without_its_events_while_redis_is_away(stream):
    r, db, emit = stream

    async def go():
        sent = [await emit("run.started")]
        r.down = True
        sent += [
            await emit("delta"),
            await emit("artifact"),
            await events.emit(emit.run_id, "run.finished", {}),
        ]
        r.down = False
        return [*sent, await emit("message")]

    assert asyncio.run(go()) == [True, False, False, None, True]
    assert db.rows == {1: "run.started", 2: "message"}
