"""The numbers of a run's events, and Redis away or empty (app/utils/events.py). No Postgres and no Redis; the streams
on the real ones: tests/control/test_tasks_events.py."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from app.utils import events
from app.utils.redact import Redactor
from app.utils.redis import k

from .fake_store import FakeRedis


class Streams(FakeRedis):
    """`xrange` and `xread` over what the script APPEND (tests/fake_store.py) wrote."""

    async def xrange(self, key, **_):
        return [(str(i), x) for i, x in enumerate(self._live(key) or [], 1)]

    async def xread(self, streams, **_):
        ((key, last),) = streams.items()
        await asyncio.sleep(0)
        new = (await self.xrange(key))[int(last.split("-")[0]) :]
        return [(key, new)] if new else []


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

    async def execute(self, _query):
        """What `since` reads when Redis has nothing: the tests that read start with nothing stored."""
        return SimpleNamespace(scalars=list)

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
    live = [int(x["seq"]) for x in r.data[k("run", emit.run_id, "events")]]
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


def test_two_events_at_the_same_moment_both_reach_a_live_reader(stream, monkeypatch):
    """C3: the first sender got its number, and the second one was faster with the stream: a reader skipped the first."""
    r, db, emit = stream
    monkeypatch.setattr(events, "streams", lambda: r)
    real, slow = r.eval, asyncio.Event()

    async def held(value, by=None):
        """For a sender that takes the number and writes the stream in two steps."""
        first = not slow.is_set()
        slow.set()
        await asyncio.sleep(0.02 if first else 0)
        return value

    async def eval_(script, n, *args):
        return await held(await real(script, n, *args))

    async def incr(key):
        return await held(await FakeRedis.incr(r, key))

    async def xadd(key, fields, **_):
        r.data.setdefault(key, []).append({name: str(v) for name, v in fields.items()})

    async def over(_source, after):
        return after >= 3

    r.eval, r.incr, r.xadd = eval_, incr, xadd
    monkeypatch.setattr(events, "_over", over)

    async def go():
        seen = []

        async def read():
            async for ev in events.follow(emit.run_id, 0):
                if ev:
                    seen.append((ev["seq"], ev["type"]))

        reader = asyncio.create_task(read())
        await asyncio.gather(*(events.emit(emit.run_id, x, {}, last=0) for x in ("task.approval_needed", "task.started")))  # fmt: skip
        await events.emit(emit.run_id, "group.finished", {}, last=0)
        await asyncio.wait_for(reader, 2)
        return seen

    seen = asyncio.run(go())
    assert [n for n, _ in seen] == [1, 2, 3], seen
    assert {kind for _, kind in seen} == {"task.approval_needed", "task.started", "group.finished"}
