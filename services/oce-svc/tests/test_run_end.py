"""How a run ends when something around it is away (R91 review): its end is stored once and is not lost, its control
channel survives a lost connection, and its result says what the agent made. No Postgres and no Redis."""

import asyncio
import json

import pytest
from app.features import execute, task_work
from app.runners import base
from app.runners.base import Control
from app.utils import events
from app.utils.redact import MASK, Redactor
from app.utils.redis import k

from .fake_run import make_ctx
from .test_events import Stored, Streams
from .test_execute import env as env  # the fixture


# ---------- the end is stored (R17, R23) ----------
def test_a_finished_run_is_stored_when_redis_is_away(env, monkeypatch):  # noqa: F811
    """From the moment the pull request is open: its own event, the keys of the run, and `run.finished`."""
    real, away, lost = execute.redis, Streams(), []

    def keys_of_the_run():
        r = real()
        r.delete = away.delete
        return r

    async def runner(ctx):
        ctx.output.append("Done.")
        ctx.result["pull_request"] = "https://git/pr/7"
        away.down = True
        lost.extend(
            [await ctx.emit("delta", {"text": "."}), await ctx.emit("artifact", {"kind": "pull_request"})]
        )

    env.runner = runner
    monkeypatch.setattr(execute, "redis", keys_of_the_run)
    monkeypatch.setattr(execute, "Emitter", events.Emitter)
    monkeypatch.setattr(events, "redis", lambda: away)
    monkeypatch.setattr(events, "Session", Stored())
    env.go()
    end = env.sets[-1]
    assert (end["status"], end["error"], end["output"]) == ("succeeded", None, "Done.")
    assert end["result"]["pull_request"] == "https://git/pr/7" and lost == [False, False]


def test_a_finished_run_is_stored_when_postgres_comes_back(env, monkeypatch):  # noqa: F811
    tries = []

    async def _set(_id, **values):
        if "status" in values:
            tries.append(values["status"])
            if len(tries) < 3:
                raise ConnectionError("postgres is away")
        return True

    monkeypatch.setattr(execute, "_set", _set)
    monkeypatch.setattr(execute, "END_PAUSES_S", (0, 0, 0))
    env.go()
    assert tries == ["succeeded"] * 3 and len(env.events.of("run.finished")) == 1


def test_a_run_that_was_marked_as_lost_says_its_end_only_once(env, monkeypatch):  # noqa: F811
    async def _set(_id, **values):
        return "status" not in values  # `recover` was faster

    monkeypatch.setattr(execute, "_set", _set)
    env.go()
    assert env.events.of("run.finished") == []


def test_nul_characters_do_not_keep_the_end_from_being_stored(env):  # noqa: F811
    async def runner(ctx):
        ctx.output.append("a\0b")
        ctx.result["files"] = [{"pa\0th": "x\0"}]

    env.runner = runner
    env.go()
    assert (env.sets[-1]["output"], env.sets[-1]["result"]) == ("ab", {"files": [{"path": "x"}]})


# ---------- the patch is what the agent wrote (T39) ----------
def test_only_known_secrets_are_cut_out_of_a_patch():
    key = "key-of-this-run-0123456789"
    plain = "+Basic responsibilities_of_the_team\n+token authentication_required\n"
    r = Redactor([key])
    same = execute.clean_result(
        {"patch": plain, "git": {"branch": "b"}, "note": "Bearer abcdefghijklmnopqrst"}, r
    )
    assert same["patch"] == plain and same["git"] == {"branch": "b"} and "abcdefghij" not in same["note"]
    cut = execute.clean_result({"patch": f"{plain}+{key}\n"}, r)
    assert cut["patch"] == f"{plain}+{MASK}\n" and "secret" in cut["git"]["patch_error"]
    assert execute.clean_result({"patch": ""}, r) == {} and execute.clean_result({}, r) == {}


# ---------- the control channel (R18) ----------
class Channel:
    """A pub/sub whose connection breaks after the messages of its script."""

    def __init__(self, server):
        self.server, self.closed = server, False

    async def subscribe(self, _name):
        if self.server.refuse:
            self.server.refuse -= 1
            raise ConnectionError("redis is starting")
        self.server.open.append(self)

    async def get_message(self, ignore_subscribe_messages=False, **_wait):
        if not ignore_subscribe_messages:
            return {"type": "subscribe"}
        if (m := await self.server.sent.get()) is None:
            raise ConnectionError("the connection was reset")
        return {"data": m if isinstance(m, str) else json.dumps(m)}

    async def aclose(self):
        self.closed = True


class Server:
    def __init__(self):
        self.sent: asyncio.Queue = asyncio.Queue()  # None: the connection breaks
        self.open, self.keys, self.refuse = [], {}, 0

    def send(self, *messages) -> None:
        for m in messages:
            self.sent.put_nowait(m)

    def pubsub(self):
        return Channel(self)

    async def get(self, key):
        return self.keys.get(key)

    async def set(self, key, value, ex=None):
        self.keys[key] = value

    async def exists(self, key):
        return int(key in self.keys)

    async def publish(self, *_):
        return 0  # nobody listens in this moment


@pytest.fixture
def server(monkeypatch) -> Server:
    s = Server()
    monkeypatch.setattr(base, "redis", lambda: s)
    monkeypatch.setattr(base, "LISTEN_AGAIN_S", 0)
    return s


def test_a_run_hears_its_messages_after_a_lost_connection(server):
    async def go():
        c = Control("run-1")
        await c.start()
        server.refuse = 2
        server.send("not json", {"type": "message", "text": "one"}, None, {"type": "message", "text": "two"})
        got = [(await asyncio.wait_for(c.queue.get(), 2))["text"] for _ in range(2)]
        await c.close()
        await asyncio.wait({c._task}, timeout=2)
        return got

    assert asyncio.run(go()) == ["one", "two"]
    assert len(server.open) == 2 and all(p.closed for p in server.open)


def test_a_stop_that_nobody_heard_is_found_after_the_lost_connection(server):
    async def go():
        c = Control("run-1")
        await c.start()
        assert await base.publish("run-1", {"type": "stop", "by": "ann"}) == 0, "no lease: nobody runs it"
        server.keys[k("lease", "run-1")] = "instance-1"
        assert await base.publish("run-1", {"type": "pause"}) == 0, "only a stop is kept"
        assert await base.publish("run-1", {"type": "stop", "by": "ann"}) == 1
        assert not c.stopped.is_set()
        server.send(None)
        await asyncio.wait_for(c.stopped.wait(), 2)
        await c.close()
        return c.pending()

    assert asyncio.run(go()) == [{"type": "stop", "by": "ann"}]


# ---------- two approvals at once (T29) ----------
def test_a_run_goes_on_only_after_its_last_approval():
    ctx = make_ctx()

    async def go():
        waits = [asyncio.create_task(ctx.control.wait_approval(a, 5)) for a in ("a", "b")]
        await asyncio.sleep(0)
        await ctx.set_status("waiting")
        for a in ("a", "b"):
            ctx.control.dispatch({"type": "approval", "approval_id": a, "decision": "accept"})
            await waits[("a", "b").index(a)]
            await ctx.set_status("running")

    asyncio.run(go())
    assert ctx.statuses == ["waiting", "waiting", "running"]


# ---------- the next attempt (R27) ----------
def test_what_a_person_asked_for_survives_a_failed_attempt():
    once = task_work.again("Use EUR, not USD", "git fetch failed")
    twice = task_work.again(once, "oce-svc restarted during the run")
    assert twice.startswith("Use EUR, not USD\n\n") and "git fetch" in once and "git fetch" not in twice
    assert "oce-svc restarted" in twice
    assert task_work.again(None, "boom") == f"{task_work.FAILED}boom\nContinue, and finish the task."
