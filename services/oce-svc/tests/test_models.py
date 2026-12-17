"""Model router (R59, plan u5-model-router.md): only enabled models and efforts; settings re-read after a change.
Runner oce (R90): the agent's own OCE Agent, model and effort; the run's ask is only reported. The Agents
themselves are in test_occ_agents.py; the push to OCE in test_occ_sync.py."""

import asyncio
from types import SimpleNamespace as NS

import pytest
from app.utils import models, occ_sync
from doublea_common.jsonrpc import RpcError

CONF = {"api_key": "sk-test-workspace-key-0000", "base_url": "https://api.openai.com/v1", "default_model": "gpt-b",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium", "high"], "default_effort": "medium"},
                   {"id": "gpt-b", "efforts": ["low", "high"], "default_effort": "low"},
                   {"id": "gpt-c", "efforts": [], "default_effort": None}]}  # fmt: skip
WS = "01a27ee6-dd07-7604-8665-5af59696ae24"


def test_enabled_model_and_effort_pass():
    assert models.pick(CONF, "gpt-a", "high") == ("gpt-a", "high")
    assert models.pick(CONF, "openai/gpt-a", "low") == (
        "gpt-a",
        "low",
    ), "the openai/ prefix is not part of the id"


def test_disallowed_model_falls_back_to_default_and_its_effort():
    assert models.pick(CONF, "gpt-9", "high") == ("gpt-b", "low")
    assert models.pick(CONF, None, None) == ("gpt-b", "low")


def test_effort_outside_the_list_is_dropped():
    assert models.pick(CONF, "gpt-a", "xhigh") == ("gpt-a", "medium")
    assert models.pick(CONF, "gpt-a", "bogus") == ("gpt-a", "medium")
    assert models.pick(CONF, "gpt-c", "high") == ("gpt-c", None), "no efforts = no reasoning setting"


def test_an_effort_without_a_model_is_for_the_default_model():
    """An agent on "Workspace default" with its own effort (R90)."""
    assert models.pick(CONF, None, "high") == ("gpt-b", "high")
    assert models.pick(CONF, None, "medium") == ("gpt-b", "low"), "not one of the default model's efforts"
    assert models.pick(CONF, "gpt-9", "high") == ("gpt-b", "low"), "a model that is off loses its effort too"


def test_no_enabled_model_is_refused():
    with pytest.raises(models.ModelError):
        models.pick({**CONF, "models": []}, "gpt-a", None)


class FakeRedis:
    """The shared generation (`oce:settings-gen:<ws>`): one store for every 'process'."""

    def __init__(self):
        self.data: dict[str, int] = {}
        self.down = False

    async def incr(self, key):
        if self.down:
            raise ConnectionError("redis down")
        self.data[key] = self.data.get(key, 0) + 1
        return self.data[key]

    async def get(self, key):
        if self.down:
            raise ConnectionError("redis down")
        return self.data.get(key)


@pytest.fixture(autouse=True)
def shared(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(models, "redis", lambda: r)
    models._cache.clear()

    async def no_oce(_ws):  # models.sync's push to OCE: test_occ_sync.py
        return {}

    monkeypatch.setattr(occ_sync, "sync_workspace", no_oce)
    return r


def _work_answers(monkeypatch, answer):
    """work-svc's `secrets.openai_key`: a dict, an exception, or a callable returning one."""
    calls = []

    async def call(*_a, **_k):
        calls.append(1)
        a = answer() if callable(answer) else answer
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(models.clients, "work", lambda: type("C", (), {"call": staticmethod(call)})())
    return calls


def _no_env(monkeypatch):
    monkeypatch.setattr(models, "env_conf", lambda: {"api_key": None, "models": [], "env": True})


def test_route_picks_and_never_returns_more_than_the_pick(monkeypatch):
    _work_answers(monkeypatch, CONF)
    r = asyncio.run(models.route(WS, "gpt-a", "high"))
    assert (r.model, r.effort, r.api_key, r.base_url, r.requested) == (
        "gpt-a", "high", CONF["api_key"], "https://api.openai.com/v1", None)  # fmt: skip
    assert (r.agent_id, r.requested_effort, r.lease, r.ws_key, r.agent_key, r.revision) == (
        None, None, None, None, None, None), "no runner: no OCE"  # fmt: skip
    r = asyncio.run(models.route(WS, "openai/gpt-9", "high"))
    assert (r.model, r.effort, r.requested) == ("gpt-b", "low", "gpt-9"), "refused model shows as requested"


def test_no_key_is_refused(monkeypatch):
    _no_env(monkeypatch)
    _work_answers(monkeypatch, {})
    with pytest.raises(models.ModelError, match="Organization settings") as e:
        asyncio.run(models.route(WS, "gpt-a", None))
    assert e.value.code == -32012


def test_env_fallback_without_a_workspace_key(monkeypatch):
    env = {**CONF, "api_key": "sk-env-0000000000", "env": True}
    monkeypatch.setattr(models, "env_conf", lambda: env)
    _work_answers(monkeypatch, {})
    assert asyncio.run(models.route(WS, "gpt-a", "low")).api_key == "sk-env-0000000000"
    assert asyncio.run(models.route(None, "gpt-a", "low")).api_key == "sk-env-0000000000"


def test_work_svc_down_refuses_and_is_not_cached(monkeypatch):
    monkeypatch.setattr(models, "env_conf", lambda: {**CONF, "api_key": "sk-env-0000000000", "env": True})
    _work_answers(monkeypatch, OSError("down"))
    with pytest.raises(models.ModelUnavailable, match="try again") as e:
        asyncio.run(models.route(WS, "gpt-a", "high"))
    assert e.value.code == -32013, "transient: work-svc answers 503, never moves to the .env key"
    _work_answers(monkeypatch, CONF)
    assert asyncio.run(models.route(WS, "gpt-a", "high")).api_key == CONF["api_key"]


def test_redis_down_refuses_like_work_svc_down(monkeypatch, shared):
    _work_answers(monkeypatch, CONF)
    shared.down = True
    with pytest.raises(models.ModelUnavailable):
        asyncio.run(models.route(WS, "gpt-a", "high"))


def test_cached_for_a_minute_while_nothing_changes(monkeypatch):
    calls = _work_answers(monkeypatch, CONF)
    asyncio.run(models.route(WS, "gpt-a", "high"))
    asyncio.run(models.route(WS, "gpt-a", "low"))
    assert len(calls) == 1


def test_a_change_reaches_every_process(monkeypatch):
    """Process B cached the old key; process A's models.sync bumps the shared generation, so B reads again."""
    from app.features import model_sync

    _no_env(monkeypatch)
    _work_answers(monkeypatch, CONF)
    asyncio.run(models.route(WS, "gpt-a", "high"))
    b_cache = dict(models._cache)  # what process B holds
    _work_answers(monkeypatch, {})
    assert asyncio.run(model_sync.models_sync(WS)) == {"ok": True}  # process A: the admin removed the key
    models._cache.update(b_cache)
    with pytest.raises(models.ModelError, match="Organization settings"):
        asyncio.run(models.route(WS, "gpt-a", "high"))  # process B


def test_an_answer_that_raced_a_change_is_read_again(monkeypatch):
    other = {**CONF, "default_model": "gpt-c"}
    answers = iter([CONF, other])

    async def call(*_a, **_k):
        a = next(answers)
        if a is CONF:  # the admin saves new settings right after this read
            await models.forget(WS)
        return a

    monkeypatch.setattr(models.clients, "work", lambda: type("C", (), {"call": staticmethod(call)})())
    assert asyncio.run(models.route(WS, None, None)).model == "gpt-c", "routed on the newer settings"


def test_settings_that_keep_changing_are_refused(monkeypatch):
    async def call(*_a, **_k):
        await models.forget(WS)
        return CONF

    monkeypatch.setattr(models.clients, "work", lambda: type("C", (), {"call": staticmethod(call)})())
    with pytest.raises(models.ModelUnavailable):
        asyncio.run(models.route(WS, "gpt-a", "high"))


def test_models_sync_checks_the_id_and_redis(shared):
    from app.features import model_sync

    with pytest.raises(RpcError) as e:
        asyncio.run(model_sync.models_sync("../../etc"))
    assert e.value.code == -32602
    shared.down = True
    with pytest.raises(RpcError) as e:
        asyncio.run(model_sync.models_sync(WS))
    assert e.value.code == -32013


# ---------- runner oce (R90): the agent's own OCE Agent; utils/occ_agents.acquire is stubbed ----------
PLANNER = {"key": "planner", "name": "Planner", "model": "gpt-a", "effort": "high"}


@pytest.fixture
def acquire(monkeypatch):
    """occ_agents.acquire as designed: (ws_key, conf, agent, lease, on_deploy) → (agent id, model, effort,
    revision); the model and effort are the agent's pick."""
    calls = []

    async def fake(ws_key, conf, agent, lease, on_deploy=None):
        calls.append(NS(ws_key=ws_key, conf=conf, agent=agent, lease=lease, on_deploy=on_deploy))
        model, effort = models.pick(conf, agent["model"], agent["effort"])
        return "agt_planner", model, effort, "rev_7"

    # models imports occ_agents lazily
    monkeypatch.setitem(vars(models), "occ_agents", NS(acquire=fake))
    return calls


def test_an_oce_run_uses_the_agents_model_and_reports_the_ask(monkeypatch, acquire):
    _work_answers(monkeypatch, CONF)
    on_deploy = object()
    r = asyncio.run(models.route(WS.upper(), "openai/gpt-b", "low", runner="oce", lease="run-1",
                                 on_deploy=on_deploy, agent=PLANNER))  # fmt: skip
    assert (r.model, r.effort) == ("gpt-a", "high"), "the agent's, not the chat's"
    assert (r.requested, r.requested_effort) == ("gpt-b", "low"), "what the chat asked is only reported"
    assert (r.agent_id, r.agent_key, r.revision, r.lease, r.ws_key) == (
        "agt_planner",
        "planner",
        "rev_7",
        "run-1",
        WS,
    )
    assert (r.api_key, r.base_url) == (CONF["api_key"], "https://api.openai.com/v1")
    (call,) = acquire
    assert (call.ws_key, call.agent, call.lease, call.on_deploy) == (WS, PLANNER, "run-1", on_deploy)


def test_an_ask_that_matches_is_not_reported(monkeypatch, acquire):
    _work_answers(monkeypatch, CONF)
    r = asyncio.run(models.route(WS, "gpt-a", "high", runner="oce", agent=PLANNER))
    assert (r.requested, r.requested_effort) == (None, None) and r.lease, "a lease of its own"
    r = asyncio.run(
        models.route(WS, None, None, runner="oce", agent={**PLANNER, "model": None, "effort": None})
    )
    assert (r.model, r.effort, r.requested, r.requested_effort) == ("gpt-b", "low", None, None)


def test_an_oce_run_on_the_env_key_stays_in_its_own_workspace(monkeypatch, acquire):
    """No `env` workspace any more: the .env key runs in the workspace's own Namespace."""
    monkeypatch.setattr(models, "env_conf", lambda: {**CONF, "api_key": "sk-env-0000000000", "env": True})
    _work_answers(monkeypatch, {})
    r = asyncio.run(models.route(WS, None, None, runner="oce", agent=PLANNER))
    assert r.ws_key == WS and r.api_key == "sk-env-0000000000"


def test_an_oce_run_needs_its_agent_and_a_key(monkeypatch, acquire):
    _work_answers(monkeypatch, CONF)
    for agent, ws in ((None, WS), ({}, WS), (PLANNER, None)):
        with pytest.raises(models.ModelUnavailable, match="save the agent again"):
            asyncio.run(models.route(ws, "gpt-a", "high", runner="oce", agent=agent))
    _no_env(monkeypatch)
    _work_answers(monkeypatch, {})
    models._cache.clear()
    with pytest.raises(models.ModelError, match="Organization settings"):
        asyncio.run(models.route(WS, None, None, runner="oce", agent=PLANNER))
    assert acquire == [], "no Agent is asked for without an agent, a workspace or a key"
