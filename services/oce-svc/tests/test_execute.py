"""features/execute.py and the start / stop side of features/runs.py (R35, R90): claim the run, route it to the
agent's own OCE Agent, report it, always release the lease, redact what failed. Postgres, Redis, the model router
and the runner are fakes.
"""

import asyncio
import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace as NS

import pytest
from app import seeds
from app.features import execute, runs, tools
from app.runners import oce
from app.runners.base import Control
from app.utils import models, occ, occ_agents
from doublea_common.jsonrpc import RpcError

from .fake_run import AGENT, MODEL_KEY, WS, Events

HARNESS = {**seeds.HARNESS[0], "model": "openai/gpt-h", "reasoning_effort": "high"}
PLANNER = {"key": "planner", "name": "Planner", "can_propose_agents": False, "prompt_version": 1,
           "model": "gpt-a", "effort": "low"}  # fmt: skip


def row(**over) -> NS:
    """A `runs` row as execute reads it."""
    base = {"id": uuid.uuid4(), "workspace_id": uuid.UUID(WS), "agent_key": "planner", "agent_user_id": uuid.uuid4(),
            "kind": "chat", "runner": "oce", "harness_key": "chat-safe", "input": {"message": "hi"},
            "trigger": {"by": "u1"}, "rules": {"tools_allow": ["web_search"]},
            "created_at": datetime(2026, 12, 17, 9, 0, tzinfo=UTC)}  # fmt: skip
    return NS(**{**base, **over})


def a_route(**over) -> NS:
    base = {"model": "gpt-a", "effort": "low", "api_key": MODEL_KEY, "base_url": "https://x", "requested": "gpt-b",
            "requested_effort": "high", "agent_id": AGENT, "lease": "run-1", "agent_key": "planner",
            "revision": "rev_7", "ws_key": WS}  # fmt: skip
    return NS(**{**base, **over})


@pytest.fixture
def env(monkeypatch):
    """execute.execute with everything around it faked. Tests set env.row, env.route (a Route, an exception or
    an async callable), env.runner (an async callable) and env.claimed."""
    e = NS(row=row(), route=a_route(), runner=None, claimed=True, harness=dict(HARNESS), routed=[], released=[],
           sets=[], events=Events(), ctx=[], controls=[], deleted=[], expired=[])  # fmt: skip

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, _model, _id):
            return e.row

    class R:
        async def hget(self, *_):
            return "run-token-0000000000"

        async def set(self, *_a, **_k): ...

        async def expire(self, key, ttl):
            e.expired.append((key, ttl))

        async def delete(self, *keys):
            e.deleted.extend(keys)

    class Ctl(Control):
        async def start(self) -> None:
            e.controls.append(self)

    async def _load(_run):
        return dict(PLANNER), e.harness, "", []

    async def _set(_rid, **values):
        e.sets.append(values)
        return True

    async def _claim(_rid):
        return e.claimed

    async def route_of(*args, **kw):
        e.routed.append((args, kw))
        if callable(e.route):
            return await e.route(**kw)
        if isinstance(e.route, Exception):
            raise e.route
        return e.route

    async def release(r):
        e.released.append(r)

    async def conf(_ws):
        return {"api_key": MODEL_KEY}

    async def runner(ctx):
        e.ctx.append(ctx)
        if e.runner:
            await e.runner(ctx)

    monkeypatch.setattr(execute, "Session", Db)
    monkeypatch.setattr(execute, "redis", lambda: R())
    monkeypatch.setattr(execute, "Control", Ctl)
    monkeypatch.setattr(execute, "Emitter", lambda *_: e.events)
    for name, fn in (("_load", _load), ("_set", _set), ("_claim", _claim)):
        monkeypatch.setattr(execute, name, fn)
    monkeypatch.setattr(models, "route", route_of)
    monkeypatch.setattr(models, "release", release, raising=False)
    monkeypatch.setattr(models, "workspace_conf", conf)
    monkeypatch.setitem(execute.RUNNERS, "oce", runner)
    e.go = lambda: asyncio.run(execute.execute(e.row.id))
    return e


def test_a_run_is_routed_to_its_agent_and_reported(env):
    async def route(on_deploy=None, **_kw):
        await on_deploy("gpt-a", "low", "waiting")  # every slot is busy first
        await on_deploy("gpt-a", "low", "starting")
        return a_route()

    env.route = route
    env.row.input = {"message": "hi", "model": "gpt-b", "effort": "high"}
    env.go()
    args, kw = env.routed[0]
    assert args == (WS, "gpt-b", "high"), "what the chat asked: only reported for an OCE run"
    assert (kw["runner"], kw["lease"], kw["agent"]["key"]) == ("oce", str(env.row.id), "planner")
    waiting, starting = env.events.of("agent.deploying")
    assert waiting == {"agent_key": "planner", "name": "Planner", "model": "gpt-a", "effort": "low",
                       "reason": "waiting"} and starting["reason"] == "starting"  # fmt: skip
    started = env.events.of("run.started")[0]
    assert {k: started[k] for k in ("agent_key", "revision", "agent_id", "model", "effort", "requested_model",
                                    "requested_effort")} == {
        "agent_key": "planner", "revision": "rev_7", "agent_id": AGENT, "model": "gpt-a", "effort": "low",
        "requested_model": "gpt-b", "requested_effort": "high"}  # fmt: skip
    assert env.sets[0]["model"] == "gpt-a" and env.sets[0]["effort"] == "low" and "status" not in env.sets[0]
    assert env.sets[-1]["status"] == "succeeded" and "doublea_web_search" in env.ctx[0].prompt.system
    assert env.ctx[0].created_at == env.row.created_at and env.ctx[0].deadline is not None


def test_the_lease_is_released_after_success_and_after_each_failure(env):
    outcomes = [None, RuntimeError("boom"), oce.NotConnected()]

    async def runner(_ctx):
        if err := outcomes.pop(0):
            raise err

    env.runner = runner
    for status in ("succeeded", "failed", "failed"):
        env.go()
        assert env.sets[-1]["status"] == status
    assert env.released == [env.route] * 3 and env.sets[-1]["error"] == occ.NOT_REACHABLE


def test_ending_a_lease_never_fails_a_run(monkeypatch):
    async def broken(_r):
        raise ConnectionError("redis down")

    monkeypatch.setattr(models, "release", broken, raising=False)
    asyncio.run(execute.end_lease(NS(lease="x")))
    asyncio.run(execute.end_lease(None))


def test_the_model_asked_for_per_runner():
    """R90: on OpenClaw Enterprise the agent's model runs; Codex takes the run's, else the agent's, else the
    harness's."""
    ask = {"model": "gpt-b", "effort": "high"}
    assert execute.ask_of(NS(runner="oce", input=ask), PLANNER, HARNESS) == ("gpt-b", "high")
    assert execute.ask_of(NS(runner="oce", input={}), PLANNER, HARNESS) == (None, None)
    assert execute.ask_of(NS(runner="codex", input=ask), PLANNER, HARNESS) == ("gpt-b", "high")
    assert execute.ask_of(NS(runner="codex", input={}), PLANNER, HARNESS) == ("gpt-a", "low")
    no_model = {**PLANNER, "model": None, "effort": None}
    assert execute.ask_of(NS(runner="codex", input={}), no_model, HARNESS) == ("openai/gpt-h", "high")


def test_the_session_key_names_the_person():
    """SEC-1: the same conversation string sent by another member is another session (and another label)."""
    conv = "alice:chat:1"
    alice = execute.session_key_of(row(trigger={"by": "alice", "conversation": conv}))
    bob = execute.session_key_of(row(trigger={"by": "bob", "conversation": conv}))
    assert alice == f"ws:{WS}:agent:planner:by:alice:alice%3Achat%3A1" and alice != bob
    assert oce.label(alice, "rev_1") != oce.label(bob, "rev_1")
    r = row(trigger={})
    assert (
        execute.session_key_of(r) == f"ws:{WS}:agent:planner:by:-:{r.id}"
    ), "no conversation: the run itself"


def test_a_colon_in_a_name_opens_nobody_elses_session():
    """SEC-4: both keys were `…:by:shop/acme:kim:1`."""
    keys = [
        execute.session_key_of(row(trigger={"by": by, "conversation": conv}))
        for by, conv in (("shop/acme", "kim:1"), ("shop/acme:kim", "1"), ("shop/acme", "kim%3A1"))
    ]
    assert len({oce.label(key, "rev_1") for key in keys}) == 3


# ---------- refused before the agent got anything (C1) ----------
def test_a_run_says_that_its_agent_got_nothing(env):
    async def said(ctx):
        ctx.output.append("Let me see.")
        raise oce.NotConnected()

    async def called(ctx):
        ctx.tool_ctx.calls = 1
        raise oce.NotConnected()

    async def not_set_up(_ctx):
        raise oce.NotConnected(occ.NOT_CONFIGURED)

    async def away(_ctx):
        raise oce.NotConnected()

    route = env.route
    for refusal, marked in (
        (models.ModelUnavailable(occ_agents.SLOTS_BUSY), True),
        (models.ModelUnavailable(occ_agents.STARTING), True),
        (models.ModelUnavailable(occ.NOT_REACHABLE), True),  # a sync told it (occ_agents._row)
        (models.ModelUnavailable(), True),
        (models.ModelUnavailable("OpenAI says the account has no credits left"), False),
        (models.ModelError("no model is enabled"), False),
    ):
        env.route = refusal
        env.go()
        assert (env.sets[-1]["status"], env.sets[-1]["error"]) == ("failed", str(refusal))
        assert env.sets[-1]["result"] == ({"refused": True} if marked else {}), refusal
    env.route = route
    for runner, marked in ((away, True), (said, False), (called, False), (not_set_up, False)):
        env.runner = runner
        env.go()
        assert ("refused" in env.sets[-1]["result"]) is marked, runner.__name__


# ---------- PROPOSE-TASKS-LOST ----------
def test_tasks_proposed_through_the_tool_reach_the_result(env):
    """The tool wrote into one dict and execute read another, so the result was always `{"tasks": []}`."""
    env.row.kind, env.row.rules = "propose", {"actions": ["task.write"]}
    tasks = [{"title": "Write tests", "estimate": 2}, {"title": "Ship it"}]

    async def runner(ctx):
        ok, _ = await tools.call(ctx.tool_ctx, ctx.tools, "tasks_propose", {"tasks": tasks})
        assert ok
        ctx.output.append("I proposed 2 tasks.")

    env.runner = runner
    env.go()
    result = env.sets[-1]["result"]
    assert [t["title"] for t in result["tasks"]] == ["Write tests", "Ship it"]
    assert env.events.of("run.finished")[0]["result"] == result


def test_a_propose_answer_in_plain_json_still_counts(env):
    env.row.kind = "propose"

    async def runner(ctx):
        ctx.output.append('Here: {"tasks": [{"title": "Write tests", "estimate": 2}]}')

    env.runner = runner
    env.go()
    assert env.sets[-1]["result"] == {"tasks": [{"title": "Write tests", "description": None, "estimate": 2}]}


@pytest.mark.parametrize(
    "raw",
    ['{"tasks": null}', '{"tasks": ["Write tests"]}', '{"tasks": {"title": "x"}}', '{"tasks": [null, 3]}',
     '{"other": 1}', "no json here", "{broken", '{"tasks": [{"title": null}, {"title": "  "}]}'],
)  # fmt: skip
def test_an_odd_propose_answer_gives_no_tasks_and_no_crash(raw):
    """PARSE-TASKS-CRASH: these raised, and a run that had finished was stored as failed."""
    assert execute.parse_tasks(raw) == []


def test_parse_tasks_skips_what_is_not_a_task():
    raw = '{"tasks": ["x", {"title": " Keep "}, {"description": "no title"}, {"title": "Sized", "estimate": "3"}]}'
    assert execute.parse_tasks(raw) == [{"title": "Keep", "description": None, "estimate": None},
                                        {"title": "Sized", "description": None, "estimate": None}]  # fmt: skip


# ---------- STOP-DURING-DEPLOY-RESURRECTS ----------
def test_a_stop_while_the_agent_deploys_ends_the_run(env):
    """Before: the run stayed queued for the whole deploy wait, Stop marked it canceled, and it ran anyway."""
    cancelled = []

    async def route(**_kw):
        env.controls[0].dispatch({"type": "stop", "by": "u1"})  # the person presses Stop during the wait
        try:
            await asyncio.sleep(30)  # the deploy
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    env.route = route
    env.go()
    assert cancelled == [True] and env.ctx == [], "the wait was cancelled and the runner never started"
    assert [s["status"] for s in env.sets] == ["canceled"] and env.events.of("run.started") == []
    assert env.events.of("run.finished")[0]["status"] == "canceled"


def test_a_run_canceled_in_the_queue_never_starts(env):
    env.claimed = False
    env.go()
    assert env.routed == [] and env.sets == [] and list(env.events) == [], "nothing runs, nothing is written"
    assert len(env.controls) == 1, "the control channel was open before the claim"


def test_stopping_a_queued_run_is_one_conditional_write(monkeypatch):
    """Both sides change the status only while it is `queued`: a stop that loses the race goes to the worker."""
    rid, sent, emitted, state = uuid.uuid4(), [], [], NS(rowcount=1)

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, q):
            assert "status" in str(q) and "UPDATE" in str(q)
            return NS(rowcount=state.rowcount)

        async def commit(self): ...

    async def _run(_id):
        return NS(id=rid, status="queued")

    async def emit(run_id, kind, data):
        emitted.append((kind, data["status"]))

    async def publish(run_id, msg):
        sent.append(msg)
        return 1

    monkeypatch.setattr(runs, "Session", Db)
    monkeypatch.setattr(runs, "_run", _run)
    monkeypatch.setattr(runs.events, "emit", emit)
    monkeypatch.setattr(runs, "publish", publish)
    assert asyncio.run(runs.runs_control(str(rid), "stop", "u1")) == {
        "run_id": str(rid),
        "status": "canceled",
    }
    assert emitted == [("run.finished", "canceled")] and sent == []
    state.rowcount = 0  # a worker claimed it in this moment
    assert asyncio.run(runs.runs_control(str(rid), "stop", "u1")) == {"run_id": str(rid), "sent": "stop"}
    assert sent == [{"type": "stop", "by": "u1"}] and len(emitted) == 1
    with pytest.raises(RpcError, match="not started"):
        asyncio.run(runs.runs_control(str(rid), "pause", "u1"))


# ---------- the harness timeout ----------
def test_time_spent_waiting_for_a_person_is_not_the_agents(env):
    """TIMEOUT-CUTS-APPROVAL-WAIT: a chat (300 s) died while its approval card (900 s) was still open."""
    env.harness["timeout_s"] = 0.05

    async def approval_wait(ctx):
        await ctx.set_status("waiting")
        await asyncio.sleep(0.15)
        await ctx.set_status("running")

    env.runner = approval_wait
    env.go()
    assert env.sets[-1]["status"] == "succeeded"
    # the /mcp key of the run lives on with each wait: it must not end before a run whose clock was held
    assert [ttl for _key, ttl in env.expired] == [3600 + 600, 3600 + 600]

    async def slow(_ctx):
        await asyncio.sleep(0.5)

    env.runner = slow
    env.go()
    assert (env.sets[-1]["status"], env.sets[-1]["error"]) == ("failed", "timed out")


# ---------- SEC-2: what failed is redacted before it is logged or stored ----------
def test_a_failure_is_logged_and_stored_without_the_key(env, caplog):
    caplog.set_level(logging.DEBUG)

    async def runner(_ctx):
        raise RuntimeError(f"upstream said: bad key {MODEL_KEY}")

    env.runner = runner
    env.go()
    env.route = models.ModelUnavailable(f"the agent could not start: {MODEL_KEY}")  # before a Route exists
    env.go()
    assert MODEL_KEY not in caplog.text and "[redacted]" in caplog.text
    assert (
        "RuntimeError" in caplog.text and "in runner" in caplog.text
    ), "what and where, without the raw text"
    for values in env.sets:
        assert MODEL_KEY not in str(values)
    assert [e["status"] for e in env.events.of("run.finished")] == ["failed", "failed"]
    assert MODEL_KEY not in str(list(env.events))


# ---------- runs.start: an agent runs only in its own workspace (R90) ----------
@pytest.mark.parametrize(
    ("home", "want"), [(None, "save the agent again"), (uuid.uuid4(), "another workspace")]
)
def test_runs_start_refuses_an_agent_outside_its_workspace(monkeypatch, home, want):
    agent = NS(
        key="planner", status="active", workspace_id=home, harness_key="chat-safe", model=None, effort=None
    )

    class Db:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def get(self, _model, _key):
            return agent

    monkeypatch.setattr(runs, "Session", Db)
    body = runs.RunStart(run_id=uuid.uuid4(), workspace_id=uuid.UUID(WS), agent_key="planner",
                         agent_user_id=uuid.uuid4(), kind="chat", input={"message": "hi"}, rules={},
                         run_token="t" * 24)  # fmt: skip
    with pytest.raises(RpcError, match=want) as e:
        asyncio.run(runs.runs_start(body))
    assert e.value.code == -32009
