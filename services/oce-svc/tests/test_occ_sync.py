"""DoubleA agents → OpenClaw Enterprise (R90, utils/occ_sync.py, utils/occ_ops.py): Namespace, Source, one
Configuration + Agent per active agent, edits, removals, drop, the generation guard and the workspace lock.
Repairs, `align` and `reconcile` are in test_occ_reconcile.py. Against FakeOcc + in-memory store and Redis
(tests/fake_store.py): no network, no Postgres.
"""

import asyncio
import uuid

import pytest
from app.features import model_sync
from app.utils import models, occ, occ_agents, occ_deploy, occ_sync
from app.utils.occ_resources import namespace_name

from .fake_store import occ_env, settle, until

KEY, KEY2 = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2, "sk-proj-" + "Q1w2E3r4T5y6U7i8O9p0" * 2
WS, WS2 = "01a27ee6-dd07-7604-8665-5af59696ae24", "01a27ee6-dd07-7604-8665-5af59696ae99"
CONF = {"api_key": KEY, "base_url": "https://api.openai.com/v1", "default_model": "gpt-a",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"},
                   {"id": "gpt-c", "efforts": [], "default_effort": None}]}  # fmt: skip
NS = r"/namespaces/[^/]+"


@pytest.fixture(autouse=True)
def restore():
    yield
    occ.use_transport(None)


@pytest.fixture
def env(monkeypatch):
    e = occ_env(monkeypatch, CONF)
    e.store.add("planner", WS, name="Planner", description="Plans the work.")
    e.store.add("coder", WS, name="Coder", model="gpt-c")
    return e


def run(coro_fn):
    """Run one scenario in one event loop, background deploys included."""

    async def main():
        out = await coro_fn()
        await settle()
        return out

    return asyncio.run(main())


def sync(ws: str = WS) -> dict:
    return run(lambda: occ_sync.sync_workspace(ws))


async def use(env, key: str, lease: str = "lease-1") -> str:
    """A run takes the agent's Agent (deploying it first) → the Agent id."""
    return (await occ_agents.acquire(WS, await models.workspace_conf(WS), env.store.registry[key], lease))[0]


def writes(env) -> list[tuple[str, str]]:
    return [(r["method"], r["path"]) for r in env.occ.requests if r["method"] in ("POST", "PATCH", "DELETE")]


def deploys(env) -> list[str]:
    return [r["path"].split("/")[4] for r in env.occ.calls("POST", NS + r"/agents/[^/]+/deploy")]


def entry(env, key: str) -> dict:
    """What the agent's Configuration in OCC says about it (agents.entries.main)."""
    return env.occ.configurations[env.store.row(key)["configuration_id"]]["values"]["agents"]["entries"][
        "main"
    ]


# ---- create ----
def test_a_new_agent_is_one_configuration_and_one_stopped_agent_named_by_its_key(env):
    res = sync()
    ns = env.store.ns[WS]
    assert res["namespace"] == ns["namespace_id"] and res["changed"] is True and res["deploying"] == []
    assert env.occ.namespaces[ns["namespace_id"]]["name"] == namespace_name(WS)
    assert res["agents"] == [
        {"key": "coder", "model": "gpt-c", "effort": None, "agent_id": env.store.row("coder")["agent_id"],
         "state": "stopped"},
        {"key": "planner", "model": "gpt-a", "effort": "medium", "agent_id": env.store.row("planner")["agent_id"],
         "state": "stopped"},
    ]  # fmt: skip
    assert env.occ.secrets == {ns["credential_source_id"]: KEY}
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]
    assert len(env.occ.configurations) == 2
    for a in env.occ.agents.values():
        assert a["executionMode"] == "embedded" and a["desiredRuntimeState"] == "stopped"
        assert a["harnessAuth"] == {"method": "credential_source", "sourceId": ns["credential_source_id"]}
        assert a["credentialSources"] == [{"sourceId": ns["credential_source_id"]}]
    assert entry(env, "planner") == {"identity": {"name": "Planner"}, "description": "Plans the work."}
    assert entry(env, "coder") == {"identity": {"name": "Coder"}}
    assert deploys(env) == [] and env.occ.pods == set(), "nothing is deployed before a run needs it"
    assert sync()["changed"] is False, "a second sync changes nothing"
    assert deploys(env) == []


def test_one_more_agent_costs_four_occ_calls(env):
    sync()
    env.store.add("tester", WS, name="Tester")
    env.occ.requests.clear()
    assert sync()["changed"] is True
    ns_id = env.store.ns[WS]["namespace_id"]
    assert [(r["method"], r["path"]) for r in env.occ.requests] == [
        ("GET", f"/namespaces/{ns_id}"), ("GET", f"/namespaces/{ns_id}/agents"),
        ("POST", f"/namespaces/{ns_id}/configurations"), ("POST", f"/namespaces/{ns_id}/agents")]  # fmt: skip


def test_an_agent_made_in_occ_before_a_crash_is_adopted_by_name(env):
    sync()
    row = env.store.row("planner")
    env.store.agents.pop(row["id"])  # its row was never saved
    assert sync()["changed"] is True
    assert env.store.row("planner")["agent_id"] == row["agent_id"], "the same Agent, not a second one"
    assert len(env.occ.agents) == 2 and len(env.occ.configurations) == 2


# ---- edit ----
def test_a_new_name_or_model_patches_the_configuration_and_redeploys_only_a_running_agent(env):
    sync()
    planner = run(lambda: use(env, "planner"))
    run(lambda: occ_agents.release(planner, "lease-1"))
    assert deploys(env) == [planner]
    env.store.add("planner", WS, name="Planner 2", description="Plans the work.", model="gpt-a", effort="low")
    env.store.add("coder", WS, name="The coder", model="gpt-c")  # stopped: only its Configuration changes
    env.occ.requests.clear()
    res = sync()
    assert res["changed"] and res["deploying"] == ["planner"]
    cfgs = {env.store.row(k)["configuration_id"] for k in ("planner", "coder")}
    assert {
        p.split("/")[-1] for m, p in writes(env) if m == "PATCH"
    } == cfgs, "values PATCHed, no Agent PATCH"
    assert entry(env, "planner")["identity"] == {"name": "Planner 2"} and entry(env, "coder")["identity"] == {
        "name": "The coder"
    }
    assert (env.store.row("planner")["model"], env.store.row("planner")["effort"]) == ("gpt-a", "low")
    assert deploys(env) == [planner], "the running Agent again, in the background; the stopped one not"
    assert env.store.row("planner")["state"] == "running" and env.store.row("coder")["state"] == "stopped"
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"], "never renamed"


def test_a_prompt_only_edit_writes_nothing_to_occ(env):
    sync()
    env.store.add("planner", WS, name="Planner", description="Plans the work.", prompt_version=7)
    env.occ.requests.clear()
    assert sync()["changed"] is False and writes(env) == []


def test_a_model_that_is_no_longer_enabled_falls_back_to_the_workspace_default(env):
    sync()
    env.answer({**CONF, "models": CONF["models"][:1]})  # gpt-c switched off
    sync()
    assert (env.store.row("coder")["model"], env.store.row("coder")["effort"]) == ("gpt-a", "medium")


# ---- disable and removals ----
def test_a_disabled_agent_loses_its_agent_then_its_configuration(env):
    sync()
    coder, ns_id = env.store.row("coder"), env.store.ns[WS]["namespace_id"]
    env.store.registry["coder"]["status"] = "disabled"
    assert sync()["changed"] and env.store.row("coder") is None
    done = writes(env)
    stop = done.index(("POST", f"/namespaces/{ns_id}/agents/{coder['agent_id']}/stop"))
    delete = done.index(("DELETE", f"/namespaces/{ns_id}/agents/{coder['agent_id']}"))
    cfg = done.index(("DELETE", f"/namespaces/{ns_id}/configurations/{coder['configuration_id']}"))
    assert stop < delete < cfg
    assert coder["agent_id"] not in env.occ.agents and coder["configuration_id"] not in env.occ.configurations
    assert [a["name"] for a in env.occ.agents.values()] == ["planner"]


def test_a_removal_waits_for_runs_in_flight(env):
    sync()

    async def scenario():
        planner = await use(env, "planner")
        env.store.registry["planner"]["status"] = "disabled"
        await occ_sync.sync_workspace(WS)
        assert planner in env.occ.agents, "a run is in flight: not deleted yet"
        await asyncio.sleep(0.05)
        await occ_agents.release(planner, "lease-1")
        return planner

    planner = run(scenario)
    assert planner not in env.occ.agents, "deleted by the background sync once the run ended"
    assert env.store.row("planner") is None


def test_old_variant_agents_and_hand_made_ones_are_removed(env):
    sync()
    ns_id = env.store.ns[WS]["namespace_id"]

    async def by_hand():
        c, made = occ.client(), []
        cs = env.store.ns[WS]["credential_source_id"]
        for name in ("dw-gpt-6-luna-minimal", "mine"):
            cfg = await c.post(f"/namespaces/{ns_id}/configurations", {"kind": "agent", "values": {}})
            made.append(await c.post(f"/namespaces/{ns_id}/agents", {
                "name": name, "configurationId": cfg["id"], "credentialSources": [{"sourceId": cs}]}))  # fmt: skip
        await c.post(f"/namespaces/{ns_id}/agents/{made[0]['id']}/deploy", {"development": True})
        return made

    made = run(by_hand)
    assert env.occ.pods == {made[0]["id"]}, "the old variant holds a pod"
    assert sync()["changed"] is True
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]
    assert len(env.occ.configurations) == 2 and env.occ.pods == set()


def test_zero_agents_keeps_the_namespace_and_the_source(env):
    sync()
    for a in env.store.registry.values():
        a["status"] = "disabled"
    res = sync()
    ns = env.store.ns[WS]
    assert res["namespace"] == ns["namespace_id"] and res["agents"] == []
    assert env.occ.agents == {} and env.occ.configurations == {} and env.store.agents == {}
    assert ns["namespace_id"] in env.occ.namespaces and env.occ.secrets == {ns["credential_source_id"]: KEY}
    assert sync()["changed"] is False


def test_no_key_drops_everything_and_a_saved_key_brings_every_agent_back(env, monkeypatch):
    sync()
    ns_id = env.store.ns[WS]["namespace_id"]
    monkeypatch.setattr(models, "env_conf", lambda: {"api_key": None, "models": [], "env": True})
    env.answer({})  # the key was removed, and there is no .env key
    res = sync()
    assert res["namespace"] == ns_id and res["changed"] and res["agents"] == []
    assert env.occ.agents == {} and env.occ.configurations == {} and env.occ.sources == {}
    assert ns_id in env.occ.namespaces and env.store.agents == {}
    assert env.store.ns[WS]["credential_source_id"] is None and env.store.ns[WS]["key_fp"] is None
    assert len(env.store.registry) == 2, "the agents stay in DoubleA"
    env.answer(CONF)
    res = run(lambda: model_sync.models_sync(WS))  # the admin saves a key
    assert res["ok"] is True and sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]
    assert list(env.occ.secrets.values()) == [KEY] and len(env.occ.namespaces) == 1


def test_no_enabled_model_drops_too(env):
    sync()
    env.answer({**CONF, "models": []})
    assert sync()["agents"] == [] and env.occ.agents == {} and env.occ.sources == {}


# ---- workspaces and keys ----
def test_two_workspaces_are_two_namespaces(env):
    env.store.add("helper", WS2, name="Helper")
    sync(), sync(WS2)
    one, two = env.store.ns[WS]["namespace_id"], env.store.ns[WS2]["namespace_id"]
    assert one != two and {n["name"] for n in env.occ.namespaces.values()} == {
        namespace_name(WS), namespace_name(WS2)}  # fmt: skip
    assert {a["name"]: a["namespaceId"] for a in env.occ.agents.values()} == {
        "coder": one, "planner": one, "helper": two}  # fmt: skip
    assert len(env.occ.sources) == 2


def test_a_workspace_on_the_env_key_gets_that_key_in_its_own_namespace(env, monkeypatch):
    env_key = "sk-env-000000000000000000000"
    monkeypatch.setattr(models, "env_conf", lambda: {**CONF, "api_key": env_key, "env": True})
    env.answer({})  # the workspace has no key of its own
    res = sync()
    ns = env.store.ns[WS]
    assert env.occ.namespaces[res["namespace"]]["name"] == namespace_name(WS), "its own, not a shared dw-env"
    assert env.occ.secrets == {ns["credential_source_id"]: env_key} and len(env.occ.agents) == 2
    assert "env" not in env.store.ns


def test_key_rotation_patches_the_source_and_redeploys_running_agents_only(env):
    sync()
    planner = run(lambda: use(env, "planner"))
    run(lambda: occ_agents.release(planner, "lease-1"))
    cs = env.store.ns[WS]["credential_source_id"]
    env.answer({**CONF, "api_key": KEY2})
    res = sync()
    assert env.occ.secrets == {cs: KEY2}, "the same Source, new secret"
    assert env.occ.calls("PATCH", NS + f"/credential-sources/{cs}")
    assert res["deploying"] == ["planner"] and deploys(env) == [planner, planner]
    assert env.store.row("coder")["state"] == "stopped", "a stopped Agent gets the new key at its next deploy"


def test_no_redeploy_while_a_run_is_in_flight(env, monkeypatch):
    monkeypatch.setattr(occ_agents, "BUSY_WAIT_S", 30)
    sync()

    async def scenario():
        planner = await use(env, "planner", "run-1")
        env.answer({**CONF, "api_key": KEY2})
        await occ_sync.sync_workspace(WS)  # the running Agent is on the old key now
        await asyncio.sleep(0.05)
        assert deploys(env) == [planner], "waits for the run"
        await occ_agents.release(planner, "run-1")
        return planner

    planner = run(scenario)
    assert deploys(env) == [planner, planner]
    assert env.store.row("planner")["last_used_at"] is not None


def test_a_key_saved_while_an_agent_deploys_is_deployed_right_after(env, monkeypatch):
    """SM-8: the sync plans nothing for a deploying row, so the deploy itself looks again when it ends."""
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.01)
    sync()
    env.occ.deploy_steps = ["queued"] * 20

    async def scenario():
        task = asyncio.create_task(use(env, "planner"))
        await until(lambda: deploys(env))
        env.answer({**CONF, "api_key": KEY2})
        assert (await occ_sync.sync_workspace(WS))["deploying"] == []
        planner = await task
        await occ_agents.release(planner, "lease-1")
        return planner

    planner = run(scenario)
    assert deploys(env) == [planner, planner], "once on the old key, then again on the new one"
    fp = env.store.row("planner")["deployed_fp"]
    assert fp.endswith(env.store.ns[WS]["key_fp"]) and env.store.row("planner")["state"] == "running"


# ---- guards ----
def test_a_stale_generation_writes_nothing_old(env):
    """The caller's settings are from before a change: the sync reads them again before any write."""
    stale = {**CONF, "_gen": 0}
    run(lambda: models.forget(WS))  # generation 1
    env.answer({**CONF, "api_key": KEY2})
    run(lambda: occ_sync.sync_workspace(WS, stale))
    assert list(env.occ.secrets.values()) == [KEY2]
    assert all(KEY not in str(r["json"]) for r in env.occ.requests)


def test_settings_that_keep_changing_write_nothing(env):
    def changing():
        env.redis.data[models._gen_key(WS)] = int(env.redis.data.get(models._gen_key(WS)) or 0) + 1
        return CONF

    env.answer(changing)
    res = sync()
    assert res["error"] and res["down"] and writes(env) == []


def test_occ_down_or_not_configured_never_crashes(env):
    env.occ.down = True
    res = sync()
    assert res["namespace"] is None and res["changed"] is False and res["down"]
    assert res["error"] == occ.NOT_REACHABLE
    occ.use_transport(env.occ.transport(), api_key="")
    assert sync()["error"] == occ.NOT_CONFIGURED


def test_one_agent_that_occ_refuses_does_not_stop_the_others(env):
    """ONE-AGENT-ERROR-ABORTS-WORKSPACE-SYNC: the answer names the agent in `errors`; `error` stays for a sync
    that failed as a whole."""
    env.store.add("zeta", WS, name="Zeta")
    sync()
    env.store.registry["zeta"][
        "name"
    ] = "Zeta 2"  # an edit OCC refuses, and a new agent before it in key order
    env.store.add("alpha", WS, name="Alpha")
    env.occ.fail("PATCH", NS + r"/configurations/[^/]+", 500, "INTERNAL", "boom", times=50)
    res = sync()
    assert "error" not in res and res["errors"] == {"zeta": "OCC 500 INTERNAL: boom"}
    assert [a["key"] for a in res["agents"]] == ["alpha", "coder", "planner"] and res["changed"] is True
    alpha = next(a for a in res["agents"] if a["key"] == "alpha")
    assert alpha["agent_id"] == env.store.row("alpha")["agent_id"] and alpha["state"] == "stopped"
    env.store.registry["zeta"]["name"] = "Zeta 3"
    env.store.add("omega", WS, name="Omega")  # after zeta in key order: it is still made
    assert [a["key"] for a in sync()["agents"]] == ["alpha", "coder", "omega", "planner"]
    env.occ._fails.clear()
    res = sync()
    assert res["errors"] == {} and entry(env, "zeta")["identity"]["name"] == "Zeta 3"
    env.occ.down = True
    env.store.registry["zeta"]["name"] = "Zeta 4"
    res = sync()
    assert res["error"] == occ.NOT_REACHABLE and res["agents"] == [] and res["errors"] == {}, "OCC down: all"


def test_a_busy_workspace_lock_asks_the_holder_for_one_more_pass(env):
    async def scenario():
        await env.redis.set("oce:occ:lock:" + WS, "other", nx=True, ex=120)
        return await occ_sync.sync_workspace(WS, wait_s=0)

    assert run(scenario)["busy"] is True and writes(env) == []
    assert run(lambda: env.redis.get("oce:occ:dirty:" + WS)) == "1"
    assert run(lambda: env.redis.get("oce:occ:lock:" + WS)) == "other", "never released by a non-owner"


def test_a_sync_that_lost_its_lock_stops_before_the_next_write(env, monkeypatch):
    """SM-9: the lock is renewed while held; a holder that lost it anyway must not write next to the new one."""
    sync()
    env.store.add("tester", WS, name="Tester")
    real = occ_sync.ops.namespace

    async def lose_it(c, ws_key):
        occ_sync._held.get().lost = True  # what the renewal reports when the stored token is not ours
        return await real(c, ws_key)

    monkeypatch.setattr(occ_sync.ops, "namespace", lose_it)
    env.occ.requests.clear()
    assert sync()["busy"] is True and writes(env) == [], "no Configuration or Agent made by the loser"
    assert run(lambda: env.redis.get("oce:occ:dirty:" + WS)) == "1"


# ---- models.sync (features/model_sync.py) ----
def test_models_sync_pushes_to_oce_and_never_fails_the_save(env):
    res = run(lambda: model_sync.models_sync(WS))
    assert res["ok"] is True and res["namespace"] == env.store.ns[WS]["namespace_id"]
    env.occ.down = True
    assert run(lambda: model_sync.models_sync(str(uuid.UUID(WS2)))) == {"ok": True, "oce": occ.NOT_REACHABLE}


def test_models_sync_answers_in_time_while_a_sync_runs_on(env, monkeypatch):
    monkeypatch.setattr(model_sync, "SYNC_WAIT_S", 0.01)

    async def slow(_ws):
        await asyncio.sleep(0.2)
        return {"namespace": "ns", "changed": True}

    monkeypatch.setattr(occ_sync, "sync_workspace", slow)

    async def scenario():
        res = await model_sync.models_sync(WS)
        await asyncio.gather(*model_sync._running)
        return res

    assert asyncio.run(scenario()) == {"ok": True, "oce": "still syncing in the background"}
