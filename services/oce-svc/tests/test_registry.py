"""The agent registry (features/registry.py, R23, R36, R90): an agent is saved in the registry and in OpenClaw
Enterprise together (all places or none for a new one), disable takes it out, the edit form gets only a profile
someone wrote, the prompt improver calls OpenAI directly, and `system.status` shows the workspace's agents in OCE.

Postgres is the in-memory `Db` below; utils/occ_sync and utils/occ_store are stubs with the frozen names.
"""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import httpx
import pytest
from app.config import settings
from app.features import registry
from app.models import Agent, HarnessProfile, PromptVersion
from app.utils import models, occ, openai_text
from doublea_common.jsonrpc import RpcError
from pydantic import ValidationError

from .fake_occ import FakeOcc

WS, OTHER_WS = "01a27ee6-dd07-7604-8665-5af59696ae24", "01a27ee6-dd07-7604-8665-5af59696ae25"
CONF = {"api_key": "sk-test-workspace-key-0000", "base_url": "https://api.openai.com/v1", "default_model": "gpt-b",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"},
                   {"id": "gpt-b", "efforts": ["low", "high"], "default_effort": "low"}]}  # fmt: skip
PLANNER = {"key": "planner", "name": "Planner", "description": "Plans the work."}
NOT_REACHABLE = "OpenClaw Enterprise is not reachable: try again in a minute (development: make oce-up)"
REFUSED = "OCC 500 INTERNAL: boom"  # what a sync says for one agent OCC refused (its `errors`)


class Db:
    """oce.agents and oce.prompt_versions in memory, as one session that every `Session()` returns."""

    def __init__(self):
        self.agents: dict[str, Agent] = {}
        self.versions: list[PromptVersion] = []
        self.queries: list[str] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def get(self, model, key, **_):
        if model is HarnessProfile:
            return NS(key=key) if key in ("chat-safe", "plan-safe") else None
        return self.agents.get(key)

    def add(self, row) -> None:
        if isinstance(row, Agent):
            self.agents[row.key] = row
        else:
            self.versions.append(row)

    async def delete(self, row) -> None:
        if isinstance(row, Agent):
            del self.agents[row.key]
        else:
            self.versions.remove(row)

    async def commit(self) -> None: ...

    async def execute(self, q):
        self.queries.append(str(q.compile(compile_kwargs={"literal_binds": True})))
        return NS(scalars=lambda: list(self.agents.values()))

    def version(self, key: str, version: int) -> PromptVersion | None:
        return next((v for v in self.versions if (v.agent_key, v.version) == (key, version)), None)


@pytest.fixture
def env(monkeypatch):
    """The registry on `Db`, the workspace's OpenAI settings (env.conf), and OCE as a stub: env.oce is what the
    next sync answers (a dict, or None = it takes every active agent of the workspace); env.left is what
    occ_store.get_agent still finds after it."""
    db = Db()
    e = NS(db=db, conf=CONF, oce=None, synced=[], left=None)

    async def _current(_db, a):
        return db.version(a.key, a.prompt_version)

    async def _last_version(_db, key):
        return max((v.version for v in db.versions if v.agent_key == key), default=0)

    async def _version(_db, key, version):
        return db.version(key, version)

    async def workspace_conf(_ws):
        return e.conf

    async def sync_workspace(ws):
        active = sorted(k for k, a in db.agents.items() if a.status == "active" and str(a.workspace_id) == ws)
        e.synced.append((ws, active))
        if e.oce is not None:
            return e.oce
        return {"namespace": "ns_1", "changed": True, "deploying": [],
                "agents": [{"key": k, "model": "gpt-b", "effort": "low", "agent_id": f"agt_{k}", "state": "stopped"}
                           for k in active]}  # fmt: skip

    async def get_agent(_ws, _key):
        return e.left

    monkeypatch.setattr(registry, "Session", lambda: db)
    for name, fn in (("_current", _current), ("_last_version", _last_version), ("_version", _version)):
        monkeypatch.setattr(registry, name, fn)
    monkeypatch.setattr(
        registry, "as_dict", lambda r: {c.key: getattr(r, c.key) for c in r.__table__.columns}
    )
    monkeypatch.setattr(models, "workspace_conf", workspace_conf)
    # registry imports them lazily
    monkeypatch.setitem(vars(registry), "occ_sync", NS(sync_workspace=sync_workspace))
    monkeypatch.setitem(vars(registry), "occ_store", NS(get_agent=get_agent))
    return e


def upsert(agent: dict, ws: str = WS, **kw) -> dict:
    async def go():
        try:
            return await registry.agents_upsert(agent, ws, **kw)
        finally:
            await asyncio.gather(*registry._running)  # the background sync after a refused create

    return asyncio.run(go())


def refused(code: int, agent: dict, ws: str = WS) -> RpcError:
    with pytest.raises(RpcError) as e:
        upsert(agent, ws)
    assert e.value.code == code
    return e.value


def disable(key: str, ws: str = WS) -> dict:
    return asyncio.run(registry.agents_disable(key, ws))


# ---------- agents.upsert: the registry and OpenClaw Enterprise together ----------
def test_a_new_agent_is_saved_with_its_workspace_and_made_in_oce(env):
    out = upsert({**PLANNER, "model": "openai/gpt-a", "effort": "low"}, created_by="u1")
    a = env.db.agents["planner"]
    assert (str(a.workspace_id), a.model, a.effort, a.status, a.can_propose_agents) == (
        WS,
        "gpt-a",
        "low",
        "active",
        False,
    )
    assert out["oce"] == {"state": "stopped", "synced": True, "agent_id": "agt_planner", "namespace_id": "ns_1",
                          "reason": None}  # fmt: skip
    assert out["prompt"]["version"] == 1 and env.db.versions[0].created_by == "u1"
    assert env.synced == [(WS, ["planner"])], "the registry is committed before the sync reads it"


def test_upsert_needs_a_workspace(env):
    assert refused(-32602, PLANNER, "not-a-workspace").message.startswith("workspace_id")
    assert env.db.agents == {} and env.synced == []


def test_a_key_of_another_workspace_is_refused(env):
    upsert(PLANNER)
    e = refused(-32009, {**PLANNER, "name": "Mine now"}, OTHER_WS)
    assert "another workspace" in e.message
    assert env.db.agents["planner"].name == "Planner" and len(env.synced) == 1, "nothing written, no sync"


def test_a_new_agent_that_oce_does_not_take_is_saved_nowhere(env):
    """All places or none: the registry row and its prompt version are deleted, work-svc gets -32013 (503)."""
    for answer, why in (({"error": NOT_REACHABLE, "down": True, "agents": []}, NOT_REACHABLE),
                        ({"namespace": "ns_1", "busy": True, "agents": []}, registry.STILL_SYNCING),
                        ({"namespace": "ns_1", "agents": [], "errors": {"planner": REFUSED}}, REFUSED),
                        ({"namespace": "ns_1", "agents": [], "errors": {"other": REFUSED}}, registry.NOT_TAKEN),
                        ({"namespace": "ns_1", "agents": []}, registry.NOT_TAKEN)):  # fmt: skip
        env.oce, env.synced = answer, []
        e = refused(-32013, PLANNER)
        assert e.message == f"{why}: the agent was not created"
        assert env.db.agents == {} and env.db.versions == []
        assert env.synced == [
            (WS, ["planner"]),
            (WS, []),
        ], "one more sync removes what OCE may have half-made"


def test_enabling_a_disabled_agent_that_oce_does_not_take_puts_it_back(env):
    upsert({**PLANNER, "model": "gpt-a", "can_propose_agents": True})
    disable("planner")
    env.oce = {"error": NOT_REACHABLE, "down": True, "agents": []}
    e = refused(-32013, {**PLANNER, "name": "Planner 2", "instructions": "A new role.", "model": None})
    assert e.message == f"{NOT_REACHABLE}: the agent was not enabled again", "it exists: not 'created'"
    a = env.db.agents["planner"]
    assert (a.status, a.name, a.model, a.prompt_version, a.can_propose_agents) == (
        "disabled",
        "Planner",
        "gpt-a",
        1,
        True,
    )
    assert [v.version for v in env.db.versions] == [1], "the prompt version of the refused save is gone"


def test_an_edit_stays_saved_when_oce_is_down(env):
    upsert(PLANNER)
    env.oce = {"error": NOT_REACHABLE, "down": True, "agents": []}
    out = upsert({**PLANNER, "name": "Planner 2", "instructions": "A new role."})
    assert env.db.agents["planner"].name == "Planner 2" and out["prompt"]["version"] == 2
    assert out["oce"] == {"state": "absent", "synced": False, "agent_id": None, "namespace_id": None,
                          "reason": NOT_REACHABLE}  # fmt: skip


def test_fields_that_are_not_sent_keep_the_stored_value(env):
    upsert({**PLANNER, "model": "gpt-a", "effort": "low", "can_propose_agents": True})
    upsert({**PLANNER, "name": "Planner 2"})  # a team owner's edit: no model, no effort, no flag
    a = env.db.agents["planner"]
    assert (a.name, a.model, a.effort, a.can_propose_agents) == ("Planner 2", "gpt-a", "low", True)
    upsert({**PLANNER, "can_propose_agents": None})  # work-svc: the caller may not set the flag
    assert a.can_propose_agents is True
    upsert(
        {**PLANNER, "model": None, "effort": None, "can_propose_agents": False}
    )  # sent: the workspace default
    assert (a.model, a.effort, a.can_propose_agents) == (None, None, False)


def test_a_model_or_effort_that_is_not_enabled_is_refused(env):
    assert "gpt-9" in refused(-32602, {**PLANNER, "model": "gpt-9"}).message
    assert "gpt-a" in refused(-32602, {**PLANNER, "model": "gpt-a", "effort": "high"}).message
    assert "gpt-b" in refused(-32602, {**PLANNER, "effort": "medium"}).message, "the default model's efforts"
    with pytest.raises(ValidationError):  # the RPC layer answers -32602 for it
        upsert({**PLANNER, "effort": "turbo"})
    assert env.db.agents == {} and env.synced == [], "nothing is written before the checks pass"
    upsert({**PLANNER, "effort": "high"})  # the workspace default model at this effort
    assert (env.db.agents["planner"].model, env.db.agents["planner"].effort) == (None, "high")


def test_an_unchanged_model_the_admin_switched_off_does_not_block_an_edit(env):
    upsert({**PLANNER, "model": "gpt-a", "effort": "low"})
    env.conf = {**CONF, "models": [CONF["models"][1]]}  # gpt-a is off now: the sync falls back to the default
    out = upsert({**PLANNER, "name": "Planner 2", "model": "gpt-a", "effort": "low"})
    assert out["name"] == "Planner 2" and out["oce"]["synced"] is True
    refused(-32602, {**PLANNER, "model": "gpt-a", "effort": "medium"})  # a new choice is checked again


def test_a_new_agent_needs_openai_but_an_edit_does_not(env):
    upsert(PLANNER)
    env.conf = {"api_key": None, "models": [], "env": True}
    e = refused(-32012, {"key": "coder", "name": "Coder"})
    assert "Organization settings" in e.message and "coder" not in env.db.agents and len(env.synced) == 1
    env.oce = {
        "namespace": "ns_1",
        "changed": True,
        "agents": [],
        "deploying": [],
    }  # the sync dropped everything
    out = upsert({**PLANNER, "name": "Planner 2"})
    assert out["oce"]["synced"] is False and out["oce"]["reason"] == registry.SET_UP_OPENAI
    env.conf = {**CONF, "models": []}
    assert "no model is enabled" in refused(-32012, {"key": "coder", "name": "Coder"}).message
    env.conf = {"unknown": True}  # work-svc did not answer: transient, nothing is guessed
    refused(-32013, {"key": "coder", "name": "Coder"})
    assert (
        upsert({**PLANNER, "name": "Planner 3"})["name"] == "Planner 3"
    ), "an edit that changes no model goes on"


def test_an_unknown_harness_is_refused(env):
    e = refused(-32004, {**PLANNER, "harness_key": "no-such"})
    assert "no-such" in e.message and env.db.agents == {}


# ---------- agents.disable ----------
def test_disable_takes_the_agent_out_of_oce(env):
    upsert(PLANNER)
    out = disable("planner")
    assert env.db.agents["planner"].status == "disabled" and out["status"] == "disabled"
    assert out["oce"] == {"removed": True, "reason": None}
    assert env.synced[-1] == (WS, []), "disabled and committed before the sync: it is no longer wanted"


def test_disable_holds_when_oce_cannot_remove_it_yet(env):
    upsert(PLANNER)
    env.left = {"agent_id": "agt_planner", "state": "running"}  # a run is in flight: removed after it
    assert disable("planner")["oce"] == {"removed": False, "reason": registry.RUN_IN_FLIGHT}
    env.oce = {"error": NOT_REACHABLE, "down": True, "agents": []}
    out = disable("planner")
    assert out["oce"] == {"removed": False, "reason": NOT_REACHABLE} and out["status"] == "disabled"


def test_disable_checks_the_agent_and_its_workspace(env):
    upsert(PLANNER)
    with pytest.raises(RpcError) as e:
        disable("planner", OTHER_WS)
    assert e.value.code == -32009 and env.db.agents["planner"].status == "active"
    with pytest.raises(RpcError) as e:
        disable("nobody")
    assert e.value.code == -32004


def test_list_can_be_one_workspace(env):
    upsert(PLANNER)
    assert [a["key"] for a in asyncio.run(registry.agents_list(WS))] == ["planner"]
    assert "workspace_id = '" + uuid.UUID(WS).hex in env.db.queries[-1]
    asyncio.run(registry.agents_list())
    assert "WHERE" not in env.db.queries[-1]
    with pytest.raises(RpcError):
        asyncio.run(registry.agents_list("nope"))


# ---------- agents.get: the edit form (R46) ----------
def get(env, profile: dict, description: str | None = "Reviews pull requests.") -> dict:
    env.db.agents["rev"] = Agent(key="rev", name="Reviewer", description=description, prompt_version=1,
                                 harness_key="chat-safe")  # fmt: skip
    env.db.versions[:] = [PromptVersion(agent_key="rev", version=1, profile=profile, body="b", hash="h")]
    return asyncio.run(registry.agents_get("rev"))


def test_a_derived_role_is_not_shown_as_typed(env):
    assert get(env, {"role": "Reviews pull requests."})["prompt"]["profile"] is None
    assert get(env, {"role": "You are Reviewer."}, description=None)["prompt"]["profile"] is None


def test_a_written_profile_is_kept(env):
    prof = {"role": "Strict API reviewer.", "goals": ["catch breaking changes"]}
    assert get(env, prof)["prompt"]["profile"] == prof
    only_role = {"role": "Strict API reviewer."}
    assert get(env, only_role)["prompt"]["profile"] == only_role
    assert {"workspace_id", "model", "effort"} <= set(get(env, prof)), "the edit form gets the R90 fields"


# ---------- agents.enhance_prompt: one direct OpenAI call, no OCE Agent ----------
PROFILE = {"key": "pr-reviewer", "name": "Reviewer", "description": "Reviews PRs", "role": "You review PRs.",
           "goals": ["find bugs"], "skills": ["sql"], "harness": "chat-safe"}  # fmt: skip


@pytest.fixture
def openai(monkeypatch, env):
    """OpenAI as a MockTransport; FakeOcc installed to prove that OCC is never called."""
    state = NS(requests=[], reply=None, occ=FakeOcc().install())

    def handler(request: httpx.Request) -> httpx.Response:
        state.requests.append(request)
        if isinstance(state.reply, httpx.Response):
            return state.reply
        part = {"type": "output_text", "text": json.dumps(PROFILE)}
        return httpx.Response(200, json={"output": [{"type": "message", "content": [part]}]})

    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    monkeypatch.setattr(openai_text, "_transport", httpx.MockTransport(handler))
    models._cache.clear()
    yield state
    FakeOcc.uninstall()


def enhance(**kw) -> dict:
    return asyncio.run(registry.agents_enhance_prompt("Reviews PRs", workspace_id=WS, **kw))


def test_enhance_works_with_zero_agents_and_never_calls_occ(env, openai):
    out = enhance()
    assert out["key"] == "pr-reviewer" and out["profile"]["role"] == "You review PRs." and out["diff"]
    (req,) = openai.requests
    body = json.loads(req.content)
    assert str(req.url) == "https://api.openai.com/v1/responses" and body["model"] == "gpt-b"
    assert req.headers["authorization"] == f"Bearer {CONF['api_key']}" and "Reviews PRs" in body["input"]
    assert openai.occ.requests == [] and env.synced == [], "no OCE Agent, no deploy, no lease"


def test_enhance_says_what_openai_said(env, openai):
    quota = {"error": {"code": "insufficient_quota", "message": "You exceeded your current quota."}}
    openai.reply = httpx.Response(429, json=quota)
    with pytest.raises(RpcError) as e:
        enhance()
    assert (e.value.code, e.value.message) == (-32013, openai_text.CREDITS)
    assert CONF["api_key"] not in e.value.message
    part = {"type": "output_text", "text": "Sure! Here is a profile."}
    openai.reply = httpx.Response(200, json={"output": [{"type": "message", "content": [part]}]})
    with pytest.raises(RpcError, match="usable profile") as e:
        enhance()
    assert e.value.code == -32013
    env.conf = {"api_key": None, "models": [], "env": True}
    with pytest.raises(models.ModelError):
        enhance()


def test_enhance_answers_before_its_caller_gives_up(env, openai, monkeypatch):
    """ENHANCE-OUTLIVES-CALLER: work-svc waits 120 s; the improver must answer first, with a reason."""
    assert registry.ENHANCE_TIMEOUT_S < 120 and registry.SYNC_WAIT_S < 120

    async def slow(*_a, **_k):
        await asyncio.sleep(5)

    monkeypatch.setattr(openai_text, "respond", slow)
    monkeypatch.setattr(registry, "ENHANCE_TIMEOUT_S", 0.05)
    with pytest.raises(RpcError) as e:
        enhance()
    assert (e.value.code, e.value.message) == (-32013, openai_text.TOO_SLOW)


# ---------- system.status (R90): OCE health, the Console link, slots, this workspace's Namespace and agents ----------
KEYS = {"oce", "sandbox_image", "openai_key_fallback", "workers", "slots", "models", "agents"}
CONSOLE = "http://console.test"


@pytest.fixture
def status_env(monkeypatch):
    """FakeOcc for health, the settings from work-svc faked, occ_agents.status and the Namespace row per workspace
    from dicts."""
    fake = FakeOcc().install()
    item = {"name": "Planner", "model": "gpt-b", "effort": "low", "reason": None, "revision": None, "error": None,
            "in_flight": 0, "last_used_at": None}  # fmt: skip
    by_ws = {WS: [{**item, "key": "planner", "agent_id": "agt_a", "namespace_id": "ns_1", "state": "running"},
                  {**item, "key": "writer", "agent_id": None, "namespace_id": "ns_1", "state": "absent",
                   "reason": "Set up OpenAI first"}],
             OTHER_WS: [{**item, "key": "coder", "agent_id": "agt_z", "namespace_id": "ns_2", "state": "stopped"}]}  # fmt: skip
    spaces = {
        WS: {"ws_key": WS, "namespace_id": "ns_1"},
        OTHER_WS: {"ws_key": OTHER_WS, "namespace_id": "ns_2"},
    }
    asked = []

    async def status(ws_key):
        asked.append(ws_key)
        return by_ws.get(ws_key, [])

    async def slots():  # every workspace's running or deploying Agents
        return {"max": settings().oce_max_running_agents, "running": 2}

    async def get_ns(ws_key):
        return spaces.get(ws_key)

    async def workspace_conf(_ws):
        return CONF

    # registry imports them lazily
    monkeypatch.setitem(vars(registry), "occ_agents", NS(status=status, slots=slots))
    monkeypatch.setitem(vars(registry), "occ_store", NS(get_ns=get_ns))
    monkeypatch.setattr(models, "workspace_conf", workspace_conf)
    monkeypatch.setattr(settings(), "oce_console_url", CONSOLE + "/")
    yield NS(fake=fake, asked=asked, spaces=spaces)
    FakeOcc.uninstall()


def test_status_shows_this_workspaces_agents_with_console_links(status_env):
    out = asyncio.run(registry.system_status(WS))
    assert set(out) == KEYS
    assert out["oce"] == {"connected": True, "occ_url": occ.TEST_URL, "health": "ok",
                          "installation_id": status_env.fake.installation_id,
                          "console_url": f"{CONSOLE}/console/agents?namespace=ns_1",
                          "namespace": {"id": "ns_1", "name": "dw-" + uuid.UUID(WS).hex}}  # fmt: skip
    planner, writer = out["agents"]
    assert (planner["key"], planner["state"]) == ("planner", "running") and status_env.asked == [WS]
    assert planner["console_url"] == f"{CONSOLE}/console/agents/agt_a?namespace=ns_1"
    assert (writer["state"], writer["reason"], writer["console_url"]) == (
        "absent",
        "Set up OpenAI first",
        None,
    )
    assert out["slots"] == {"max": settings().oce_max_running_agents, "running": 2}, "over every workspace"
    assert out["models"] == [
        {"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium", "default": False},
        {"id": "gpt-b", "efforts": ["low", "high"], "default_effort": "low", "default": True},
    ]
    assert CONF["api_key"] not in json.dumps(out) and occ.TEST_KEY not in json.dumps(out)
    other = asyncio.run(registry.system_status(OTHER_WS))
    assert [a["key"] for a in other["agents"]] == ["coder"], "another workspace sees only its own"
    assert other["oce"]["namespace"]["id"] == "ns_2"


def test_status_names_the_namespace_as_oce_has_it(status_env):
    """A Namespace made again after a delete in the Console is `dw-<hex>-2` (OCC keeps the old name reserved)."""
    name = "dw-" + uuid.UUID(WS).hex + "-2"
    status_env.fake.namespaces["ns_1"] = {"id": "ns_1", "name": name, "status": "ready"}
    assert asyncio.run(registry.system_status(WS))["oce"]["namespace"] == {"id": "ns_1", "name": name}


def test_status_before_the_workspace_has_a_namespace(status_env, monkeypatch):
    status_env.spaces.clear()
    monkeypatch.setattr(settings(), "oce_console_url", "")  # the Console is on OCC's own address then
    monkeypatch.setattr(settings(), "occ_url", "http://occ.local:3000/")
    out = asyncio.run(registry.system_status(WS))
    assert (
        out["oce"]["namespace"] is None
        and out["oce"]["console_url"] == "http://occ.local:3000/console/agents"
    )


def test_status_when_occ_is_unreachable(status_env):
    status_env.fake.down = True
    out = asyncio.run(registry.system_status(WS))
    assert set(out) == KEYS and out["agents"] == [] and status_env.asked == []
    assert out["oce"] == {"connected": False, "occ_url": occ.TEST_URL, "health": "unreachable (make oce-up)",
                          "console_url": f"{CONSOLE}/console/agents", "namespace": None}  # fmt: skip
    assert out["slots"]["running"] == 0 and [m["id"] for m in out["models"]] == ["gpt-a", "gpt-b"]
