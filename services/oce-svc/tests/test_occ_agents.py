"""OCE Agents at run time (R90, utils/occ_agents.py, occ_deploy.py, occ_locks.py): deploy only when a run needs
it, reuse, LRU stop at the cap, no other agent's Agent, waiting for a slot, runs in flight protect their Agent,
failed deploys, idle stop, status, locks and leases. Against FakeOcc + in-memory store and Redis."""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from app.utils import models, occ, occ_agents, occ_deploy, occ_locks, occ_sync

from .fake_occ import BILLING
from .fake_store import occ_env, settle

KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2
WS, WS2 = "01a27ee6-dd07-7604-8665-5af59696ae24", "01a27ee6-dd07-7604-8665-5af59696ae99"
CONF = {"api_key": KEY, "base_url": "https://api.openai.com/v1", "default_model": "gpt-a",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"},
                   {"id": "gpt-c", "efforts": [], "default_effort": None}]}  # fmt: skip
NS = r"/namespaces/[^/]+"
STOP = NS + r"/agents/[^/]+/stop"


@pytest.fixture(autouse=True)
def restore():
    yield
    occ.use_transport(None)


@pytest.fixture
def env(monkeypatch):
    e = occ_env(monkeypatch, CONF)
    e.store.add("planner", WS, name="Planner")
    e.store.add("coder", WS, name="Coder", model="gpt-c")
    e.store.add("tester", WS, name="Tester", effort="low")
    asyncio.run(occ_sync.sync_workspace(WS))  # three stopped Agents, nothing deployed
    e.occ.requests.clear()
    return e


def run(coro_fn):
    async def main():
        out = await coro_fn()
        await settle()
        return out

    return asyncio.run(main())


def deploys(env) -> list[str]:
    return [r["path"].split("/")[4] for r in env.occ.calls("POST", NS + r"/agents/[^/]+/deploy")]


def stops(env) -> list[str]:
    return [r["path"].split("/")[4] for r in env.occ.calls("POST", STOP)]


def agent(env, key: str) -> str:
    return env.store.row(key)["agent_id"]


async def acquire(env, key: str, lease: str = "lease-1", ws: str = WS, **kw):
    return await occ_agents.acquire(ws, await models.workspace_conf(ws), env.store.registry[key], lease, **kw)


def used(env, key: str, **ago) -> None:
    """The agent's Agent was last used (and deployed) this long ago."""
    when = datetime.now(UTC) - timedelta(**ago)
    env.store.agents[env.store.row(key)["id"]].update(last_used_at=when, deploy_requested_at=when)


def idle(env, *keys: str) -> None:
    """Deploy these agents' Agents and end their runs."""

    async def go():
        for n, key in enumerate(keys):
            await occ_agents.release((await acquire(env, key, f"warm-{n}"))[0], f"warm-{n}")

    run(go)
    env.occ.requests.clear()


# ---- acquire ----
def test_the_first_run_deploys_the_agents_own_agent_and_waits(env):
    told = []
    got = run(lambda: acquire(env, "planner", on_deploy=lambda *a: told.append(a)))
    row = env.store.row("planner")
    assert got == (row["agent_id"], "gpt-a", "medium", row["deployed_revision_id"])
    assert got[3].startswith("rev_") and got[3] == env.occ.agents[got[0]]["activeRevisionId"]
    assert deploys(env) == [got[0]] and told == [("gpt-a", "medium", "starting")], "announced once"
    assert row["state"] == "running" and run(lambda: occ_agents.in_flight(got[0])) == 1
    assert env.store.row("coder")["state"] == "stopped", "no other Agent is deployed with it"


def test_a_running_agent_is_reused_at_once(env):
    idle(env, "planner")
    told = []
    got = run(lambda: acquire(env, "planner", on_deploy=lambda *a: told.append(a)))
    assert got[:3] == (agent(env, "planner"), "gpt-a", "medium") and deploys(env) == [] and told == []


def test_model_and_effort_are_the_agents_own(env):
    assert run(lambda: acquire(env, "coder"))[1:3] == ("gpt-c", None)
    assert run(lambda: acquire(env, "tester", "lease-2"))[1:3] == ("gpt-a", "low")


def test_an_agent_that_is_not_in_oce_yet_is_synced_first(env):
    env.store.add("fresh", WS, name="Fresh")
    got = run(lambda: acquire(env, "fresh"))
    assert env.occ.agents[got[0]]["name"] == "fresh" and env.store.row("fresh")["state"] == "running"


def test_a_third_agent_stops_the_one_unused_longest(env):
    idle(env, "planner", "coder")
    used(env, "planner", minutes=5)
    used(env, "coder", minutes=1)
    got = run(lambda: acquire(env, "tester"))
    assert got[0] == agent(env, "tester") and stops(env) == [agent(env, "planner")]
    assert [env.store.row(k)["state"] for k in ("planner", "coder", "tester")] == [
        "stopped",
        "running",
        "running",
    ]
    assert env.occ.pods == {agent(env, "coder"), agent(env, "tester")}


def test_an_agent_with_a_run_in_flight_is_never_stopped_for_another(env):
    idle(env, "coder")
    used(env, "coder", minutes=1)

    async def scenario():
        await acquire(env, "planner", "busy-run")
        used(env, "planner", minutes=30)  # unused longest, but a run is in flight on it
        return await acquire(env, "tester", "lease-2")

    assert run(scenario)[0] == agent(env, "tester")
    assert stops(env) == [agent(env, "coder")] and env.store.row("planner")["state"] == "running"


def test_every_slot_busy_waits_then_refuses_and_never_uses_another_agents_agent(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_deploy_wait_s", 0.05)
    told = []

    async def scenario():
        await acquire(env, "planner", "run-1")
        await acquire(env, "coder", "run-2")
        env.occ.requests.clear()
        await acquire(env, "tester", "run-3", on_deploy=lambda *a: told.append(a))

    with pytest.raises(models.ModelUnavailable, match="all agent slots are busy: try again") as e:
        run(scenario)
    assert e.value.code == -32013 and told == [("gpt-a", "low", "waiting")], "told once why it waits"
    assert stops(env) == [] and deploys(env) == [], "a run in flight is never cut"
    assert [run(lambda k=k: occ_agents.in_flight(agent(env, k))) for k in ("planner", "coder", "tester")] == [
        1, 1, 0], "the refused run left no lease, and took nobody else's Agent"  # fmt: skip


def test_a_run_that_waits_for_a_slot_gets_it_when_another_run_ends(env):
    told = []

    async def scenario():
        planner = (await acquire(env, "planner", "run-1"))[0]
        await acquire(env, "coder", "run-2")
        waiting = asyncio.create_task(acquire(env, "tester", "run-3", on_deploy=lambda *a: told.append(a[2])))
        await asyncio.sleep(0.05)
        assert not waiting.done()
        await occ_agents.release(planner, "run-1")
        return await waiting

    assert run(scenario)[0] == agent(env, "tester")
    assert told == ["waiting", "starting"] and stops(env) == [agent(env, "planner")]


def test_a_deploy_wait_that_runs_out_is_refused_and_the_deploy_goes_on(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_deploy_wait_s", 0.05)
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.01)
    env.occ.deploy_steps = ["queued"] * 15

    async def scenario():
        with pytest.raises(models.ModelUnavailable, match="still starting"):
            await acquire(env, "planner")
        assert env.store.row("planner")["state"] == "deploying"

    run(scenario)
    assert env.store.row("planner")["state"] == "running", "the deploy went on in the background"
    assert run(lambda: occ_agents.in_flight(agent(env, "planner"))) == 0


def test_occ_down_is_a_readable_unavailable(env):
    env.occ.down = True
    env.answer({**CONF, "api_key": "sk-proj-" + "N3wK3y0000" * 4})  # forces a sync
    with pytest.raises(models.ModelUnavailable, match="not reachable"):
        run(lambda: acquire(env, "planner"))


# ---- failed deploys ----
def test_a_failed_deploy_is_stopped_at_once_and_frees_its_slot(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_max_running_agents", 1)
    env.occ.fail_next_deploy = BILLING
    with pytest.raises(models.ModelUnavailable, match="no credits left") as e:
        run(lambda: acquire(env, "planner"))
    assert e.value.code == -32013
    row = env.store.row("planner")
    assert row["state"] == "failed" and row["error"]["detail"] == "billing"
    assert stops(env) == [row["agent_id"]] and env.occ.pods == set(), "no pod left that no slot counts"
    assert run(occ_agents.slots) == {"max": 1, "running": 0}
    assert run(lambda: acquire(env, "coder", "lease-2"))[0] == agent(env, "coder"), "the only slot is free"


def test_a_failed_agent_is_retried_once_a_minute_counted_from_the_failure(env):
    env.occ.fail_next_deploy = BILLING
    with pytest.raises(models.ModelUnavailable, match="no credits left"):
        run(lambda: acquire(env, "planner"))
    with pytest.raises(models.TooSoon, match="no credits left"):
        run(lambda: acquire(env, "planner"))
    assert (
        len(deploys(env)) == 1
    ), "inside the minute: the reason, no new deploy (a task then waits, and counts no failure)"
    row = env.store.row("planner")
    assert occ_deploy.age(row["deploy_requested_at"]) < 5, "the window starts when the deploy failed (SM-5)"
    env.store.agents[row["id"]]["deploy_requested_at"] = datetime.now(UTC) - timedelta(minutes=2)
    assert run(lambda: acquire(env, "planner"))[0] == row["agent_id"]
    assert len(deploys(env)) == 2
    assert run(lambda: occ_agents.in_flight(row["agent_id"])) == 1, "failed tries left no lease behind"


def test_a_deploy_known_to_fail_never_stops_a_working_agent(env):
    """SM-5: the retry of a failed deploy takes a free slot only."""
    idle(env, "coder", "tester")
    row = env.store.row("planner")
    fp = occ_deploy.deploy_fp(row["conf_fp"], env.store.ns[WS]["key_fp"])
    env.store.agents[row["id"]].update(state="failed", deployed_fp=fp, error={"code": "X", "detail": "billing"},
                                       deploy_requested_at=datetime.now(UTC) - timedelta(minutes=5))  # fmt: skip
    with pytest.raises(models.ModelUnavailable, match="no credits left"):
        run(lambda: acquire(env, "planner"))
    assert stops(env) == [] and deploys(env) == []
    assert [env.store.row(k)["state"] for k in ("coder", "tester")] == ["running", "running"]


def test_a_stop_that_occ_refused_does_not_free_the_slot(env, monkeypatch):
    """stop-error-counts-as-stopped / SM-6: the pod still runs, so no other Agent is deployed next to it."""
    monkeypatch.setattr(occ_agents.settings(), "oce_max_running_agents", 1)
    monkeypatch.setattr(occ_agents.settings(), "oce_deploy_wait_s", 0.05)
    idle(env, "planner")
    env.occ.fail("POST", STOP, 503, "DEPENDENCY_UNAVAILABLE", times=50)
    with pytest.raises(models.ModelUnavailable, match="all agent slots are busy"):
        run(lambda: acquire(env, "coder"))
    assert env.store.row("planner")["state"] == "running" and deploys(env) == []
    assert env.occ.pods == {agent(env, "planner")} and run(occ_agents.slots) == {"max": 1, "running": 1}
    env.occ._fails.clear()
    env.occ.fail("POST", STOP, 409, "RESOURCE_CONFLICT")  # already stopped: that counts as stopped
    assert run(lambda: acquire(env, "coder"))[0] == agent(env, "coder")


def test_idle_stop_keeps_an_agent_whose_stop_failed(env):
    idle(env, "planner")
    used(env, "planner", hours=1)
    env.occ.down = True
    assert run(occ_agents.stop_idle) == [] and env.store.row("planner")["state"] == "running"


# ---- idle stop ----
def test_idle_stop_treats_every_agent_the_same(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_max_running_agents", 4)
    idle(env, "planner", "coder")
    run(lambda: acquire(env, "tester", "busy-run"))
    for key in ("planner", "coder", "tester"):
        used(env, key, hours=1)
    stopped = run(occ_agents.stop_idle)
    assert [r["agent_key"] for r in stopped] == ["coder", "planner"], "no default is kept warm"
    assert sorted(stops(env)) == sorted(
        [agent(env, "coder"), agent(env, "planner")]
    ), "not the one with a run"
    assert env.store.row("tester")["state"] == "running" and env.occ.pods == {agent(env, "tester")}


def test_the_idle_clock_starts_again_at_a_deploy(env):
    """SM-4: an old last_used_at does not make a fresh deploy idle at once."""
    idle(env, "planner")
    row = env.store.row("planner")
    env.store.agents[row["id"]].update(last_used_at=datetime.now(UTC) - timedelta(hours=2),
                                       deploy_requested_at=datetime.now(UTC))  # fmt: skip
    assert run(occ_agents.stop_idle) == [] and stops(env) == []
    assert occ_deploy.used(env.store.row("planner")) == env.store.row("planner")["deploy_requested_at"]


# ---- status ----
def test_status_has_one_item_per_active_agent_with_its_state(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_max_running_agents", 4)
    env.store.add("fresh", WS, name="Fresh")  # saved, not in OCE yet
    env.store.add("retired", WS, status="disabled")
    env.store.add("helper", WS2, name="Helper")
    env.occ.deploy_steps = ["queued"] * 2

    async def scenario():
        await occ_sync.sync_workspace(WS2)
        await acquire(env, "planner")
        env.occ.fail_next_deploy = BILLING
        with pytest.raises(models.ModelUnavailable):
            await acquire(env, "coder", "lease-2")
        row = env.store.row("tester")
        env.store.agents[row["id"]].update(state="deploying", deploy_requested_at=datetime.now(UTC))
        return await occ_agents.status(WS)

    items = {i["key"]: i for i in run(scenario)}
    assert list(items) == ["coder", "fresh", "planner", "tester"], "active agents of this workspace only"
    assert {k: i["state"] for k, i in items.items()} == {
        "coder": "failed", "fresh": "absent", "planner": "running", "tester": "deploying"}  # fmt: skip
    planner, ns_id = items["planner"], env.store.ns[WS]["namespace_id"]
    assert planner == {"key": "planner", "name": "Planner", "model": "gpt-a", "effort": "medium",
                       "agent_id": agent(env, "planner"), "namespace_id": ns_id, "state": "running",
                       "reason": None, "revision": env.store.row("planner")["deployed_revision_id"],
                       "error": None, "in_flight": 1, "last_used_at": None}  # fmt: skip
    assert "no credits left" in items["coder"]["reason"] and items["coder"]["error"]["detail"] == "billing"
    assert items["coder"]["model"] == "gpt-c" and items["coder"]["effort"] is None
    assert items["fresh"]["reason"] == occ_agents.ABSENT and items["fresh"]["agent_id"] is None
    assert (items["fresh"]["model"], items["fresh"]["effort"]) == ("gpt-a", "medium"), "what it will run on"
    assert run(occ_agents.slots) == {"max": 4, "running": 2}, "running and deploying, over every workspace"


def test_status_says_why_an_agent_is_not_in_oce_and_survives_occ_being_down(env, monkeypatch):
    idle(env, "planner")
    env.occ.agents[agent(env, "coder")]["desiredRuntimeState"] = "running"  # started by hand in the Console
    env.occ.agents[agent(env, "coder")]["activeRevisionId"] = "rev_by-hand"
    del env.occ.agents[agent(env, "tester")]  # deleted by hand
    live = {i["key"]: (i["state"], i["revision"]) for i in run(lambda: occ_agents.status(WS))}
    assert live["coder"] == ("running", "rev_by-hand") and live["tester"] == ("absent", None)
    env.occ.down = True
    saved = {i["key"]: i["state"] for i in run(lambda: occ_agents.status(WS))}
    assert saved == {"coder": "stopped", "planner": "running", "tester": "stopped"}, "as last saved"
    env.occ.down = False
    monkeypatch.setattr(models, "env_conf", lambda: {"api_key": None, "models": [], "env": True})
    env.answer({})
    run(lambda: occ_sync.sync_workspace(WS))  # no key: everything leaves OCE
    assert {(i["state"], i["reason"]) for i in run(lambda: occ_agents.status(WS))} == {
        ("absent", "Set up OpenAI first")}  # fmt: skip
    env.answer({**CONF, "models": []})
    assert {i["reason"] for i in run(lambda: occ_agents.status(WS))} == {"Enable a model first"}


# ---- locks and leases ----
def test_a_lock_is_renewed_while_held_and_released_only_by_its_owner(env):
    """SM-9: work longer than the TTL keeps the lock; a holder that lost it never deletes the new holder's."""

    async def scenario():
        async with occ_locks.lock("oce:occ:lock:t", 0, 0.09) as held:
            await asyncio.sleep(0.3)  # three TTLs
            assert await env.redis.get("oce:occ:lock:t") == held.token and held.lost is False
            with pytest.raises(occ_locks.Busy):
                async with occ_locks.lock("oce:occ:lock:t", 0, 0.09):
                    pass
            await env.redis.set("oce:occ:lock:t", "someone-else")  # as after a Redis flush and a new holder
            await asyncio.sleep(0.1)
            assert held.lost is True
        return await env.redis.get("oce:occ:lock:t")

    assert run(scenario) == "someone-else"
    assert run(lambda: env.redis.get("oce:occ:lock:t")) == "someone-else", "no renewal left behind either"


def test_a_lease_is_short_and_kept_alive_only_while_its_run_lives(env, monkeypatch):
    """SM-3: a process that dies leaves leases that end by themselves in LEASE_TTL_S, not in two hours."""
    monkeypatch.setattr(occ_locks, "LEASE_TTL_S", 0.2)
    monkeypatch.setattr(occ_locks, "LEASE_RENEW_S", 0.05)

    async def scenario():
        await occ_locks.hold("agt_live", "run-1")
        await occ_locks.hold("agt_dead", "run-2")
        occ_locks._leases.pop(("agt_dead", "run-2")).cancel()  # its process died: nobody renews
        await asyncio.sleep(0.5)
        counts = await occ_locks.in_flight("agt_live"), await occ_locks.in_flight("agt_dead")
        await occ_locks.unhold("agt_live", "run-1")
        await asyncio.sleep(0.1)
        return counts, await occ_locks.in_flight("agt_live"), dict(occ_locks._leases)

    assert run(scenario) == ((1, 0), 0, {}), "renewed while alive; gone after the TTL; never put back"
    assert occ_locks.LEASE_TTL_S < 300


def test_shutdown_ends_this_process_s_leases_and_background_work(env):
    async def scenario():
        planner = (await acquire(env, "planner", "run-1"))[0]
        occ_agents.schedule(WS, ["planner"], [planner])
        await occ_agents.shutdown()
        return planner, await occ_agents.in_flight(planner)

    planner, left = asyncio.run(scenario())
    assert left == 0 and occ_agents._drains == {} and occ_locks._leases == {}
    assert env.store.row("planner")["state"] == "running" and stops(env) == []


def test_release_ends_the_lease_and_marks_the_agent_used(env):
    before = time.time()
    planner = run(lambda: acquire(env, "planner"))[0]
    run(lambda: occ_agents.release(planner, "lease-1"))
    assert run(lambda: occ_agents.in_flight(planner)) == 0
    assert env.store.row("planner")["last_used_at"].timestamp() >= before - 1
