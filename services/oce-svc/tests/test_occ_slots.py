"""OCE Agent slots, deploys and leases under races and failures (R90 review, utils/occ_agents.py, occ_deploy.py,
occ_locks.py): a row another process marked, a deploy nobody can follow, superseded and stopped deployments, two
redeploys of one change, a failed deploy whose stop failed, a cancelled LRU stop, values that change while a run
waits, a lease Redis lost, and a running Agent on old values. Against FakeOcc + in-memory store and Redis.
"""

import asyncio
import time
from datetime import UTC, datetime, timedelta

import pytest
from app.utils import models, occ, occ_agents, occ_deploy, occ_locks, occ_sync

from .fake_occ import BILLING
from .fake_store import occ_env, settle, until

KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2
WS = "01a27ee6-dd07-7604-8665-5af59696ae24"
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


def path(env, key: str) -> str:
    return f"/namespaces/{env.store.ns[WS]['namespace_id']}/agents/{agent(env, key)}"


async def acquire(env, key: str, lease: str = "lease-1", **kw):
    return await occ_agents.acquire(WS, await models.workspace_conf(WS), env.store.registry[key], lease, **kw)


async def warm(env, *keys: str) -> None:
    """Deploy these agents' Agents and end their runs."""
    for n, key in enumerate(keys):
        await occ_agents.release((await acquire(env, key, f"warm-{n}"))[0], f"warm-{n}")
    await settle()
    env.occ.requests.clear()


def fresh_fp(env, key: str) -> str:
    return occ_deploy.deploy_fp(env.store.row(key)["conf_fp"], env.store.ns[WS]["key_fp"])


# ---- SL-1: a row that another process marked after this run read it ----
def test_a_deploy_another_process_just_asked_for_is_followed_not_reset(env, monkeypatch):
    real_place, other = occ_agents._place, {}

    async def place(row, ns_id, fp, evict=True):
        # worker B won the slots lock first: it marked the row, and its POST /deploy is still on the wire
        await occ_deploy.mark(row, fp)

        async def post():
            await asyncio.sleep(0.02)
            await occ.client().post(path(env, "planner") + "/deploy", {"development": True})

        other["post"] = asyncio.create_task(post())
        monkeypatch.setattr(occ_agents, "_place", real_place)
        return await real_place(
            row, ns_id, fp, evict
        )  # worker A: read the row before the mark, sees `deploying`

    monkeypatch.setattr(occ_agents, "_place", place)
    got = run(lambda: acquire(env, "planner"))
    row = env.store.row("planner")
    assert (
        len(deploys(env)) == 1
    ), "worker A waited for B's deploy: it did not write `stopped` and deploy again"
    assert row["state"] == "running" and got[3] == row["deployed_revision_id"]


def test_adopt_never_writes_over_a_row_that_was_marked_again(env):
    async def scenario():
        row = await occ_deploy.mark(env.store.row("planner"), "fp-1")
        stale = {
            **row,
            "deploy_requested_at": datetime.now(UTC) - timedelta(seconds=30),
        }  # read before the mark
        return await occ_deploy._adopt(stale, env.store.ns[WS]["namespace_id"])

    assert (
        run(scenario) is None
    ), "OCC shows no deploy for the old mark, but the row is not this reader's any more"
    assert (
        env.store.row("planner")["state"] == "deploying" and env.store.row("planner")["deployed_fp"] == "fp-1"
    )


# ---- SL-2: a deploy whose follow ends without an end ----
def test_a_run_does_not_spin_when_its_agent_is_deleted_while_it_deploys(env, monkeypatch):
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.01)
    env.occ.deploy_steps = ["queued"] * 1000
    adopts, real = [], occ_deploy._adopt

    async def adopt(row, ns_id):
        adopts.append(row["id"])
        return await real(row, ns_id)

    monkeypatch.setattr(occ_deploy, "_adopt", adopt)

    async def scenario():
        task = asyncio.create_task(acquire(env, "planner"))
        await until(lambda: deploys(env))
        del env.occ.agents[agent(env, "planner")]  # deleted in the OCE Console
        t0 = time.monotonic()
        with pytest.raises(models.ModelUnavailable, match="could not start in OpenClaw Enterprise"):
            await task
        return time.monotonic() - t0

    assert run(scenario) < 2 and len(adopts) <= 2, "the run got its answer at once, with no busy loop"
    assert env.store.row("planner")["state"] == "failed", "and the row does not hold a slot as `deploying`"
    assert run(occ_agents.slots)["running"] == 0


def test_a_deploy_nobody_follows_is_polled_slowly_while_occ_is_down(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_deploy_wait_s", 0.2)
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.02)
    monkeypatch.setattr(occ_deploy, "ADOPT_AFTER_S", 0.05)
    adopts, real = [], occ_deploy._adopt

    async def adopt(row, ns_id):
        adopts.append(row["id"])
        return await real(row, ns_id)

    monkeypatch.setattr(occ_deploy, "_adopt", adopt)

    async def scenario():
        await occ_deploy.mark(env.store.row("planner"), "fp")  # asked for by a process that is gone now
        env.occ.down = True
        with pytest.raises(models.ModelUnavailable, match="still starting"):
            await acquire(env, "planner")
        state = env.store.row("planner")["state"]
        env.occ.down = False  # OCC is back: the same follow reads the end (OCC has no deploy: stopped)
        await settle()
        return state

    assert run(scenario) == "deploying" and len(adopts) == 1, "one follow, POLL_S between its tries"
    assert env.store.row("planner")["state"] == "stopped" and deploys(env) == []


def test_the_follow_ends_a_deploying_row_whose_agent_is_gone(env):
    async def scenario():
        row = await occ_deploy.mark(env.store.row("planner"), "fp")
        del env.occ.agents[row["agent_id"]]
        return await occ_deploy._adopt(row, env.store.ns[WS]["namespace_id"])

    assert run(scenario)["state"] == "stopped" and run(occ_agents.slots)["running"] == 0


# ---- SL-3: OCC says `failed` for a deployment that did not fail ----
def test_a_superseded_deploy_follows_the_newer_one_and_stops_nothing(env, monkeypatch):
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.005)
    env.occ.deploy_steps = ["queued"] * 4

    async def scenario():
        task = asyncio.create_task(acquire(env, "planner"))
        await until(lambda: deploys(env))
        newer = await occ.client().post(
            path(env, "planner") + "/deploy", {"development": True}
        )  # the Console
        return await task, newer["id"]

    got, newer = run(scenario)
    row = env.store.row("planner")
    assert [d["error"] and d["error"]["code"] for d in env.occ.deployments.values()] == [
        "REVISION_SUPERSEDED", None], "OCC reports the first as failed"  # fmt: skip
    assert row["state"] == "running" and row["deployed_revision_id"] == newer == got[3]
    assert stops(env) == [] and env.occ.pods == {row["agent_id"]}, "the newer deploy was not stopped under it"


def test_a_deploy_ended_by_a_stop_is_stopped_not_failed(env, monkeypatch):
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.005)
    env.occ.deploy_steps = ["queued"] * 4

    async def scenario():
        row = await occ_deploy.mark(env.store.row("planner"), fresh_fp(env, "planner"))
        task = occ_deploy.start(row, env.store.ns[WS]["namespace_id"], row["deployed_fp"])
        await until(lambda: deploys(env))
        await occ.client().post(path(env, "planner") + "/stop")  # a person, in the Console
        return await task

    assert run(scenario)["state"] == "stopped"
    row = env.store.row("planner")
    assert row["error"] is None and row["deployed_fp"] is None, "no failure, so no retry window either"
    assert len(stops(env)) == 1, "only the person's stop: oce-svc sent none"


# ---- SL-4: one redeploy per change ----
def test_two_processes_that_planned_the_same_redeploy_deploy_once(env, monkeypatch):
    async def scenario():
        planner = (await acquire(env, "planner", "run-1"))[0]
        await settle()
        env.occ.requests.clear()
        env.store.agents[env.store.row("planner")["id"]]["deployed_fp"] = "old"  # the key changed
        real_start = occ_deploy.start

        def start(row, ns_id, fp):
            occ_deploy._deploys.pop(row["agent_id"], None)  # the other process has its own, empty task table
            return real_start(row, ns_id, fp)

        monkeypatch.setattr(occ_deploy, "start", start)
        a = asyncio.create_task(occ_agents._redeploy(WS, "planner"))
        await asyncio.sleep(0.01)
        b = asyncio.create_task(occ_agents._redeploy(WS, "planner"))
        await asyncio.sleep(0.02)
        assert env.store.row("planner")["state"] == "running" and deploys(env) == [], "both wait for the run"
        await occ_agents.release(planner, "run-1")
        await asyncio.gather(a, b)

    run(scenario)
    row = env.store.row("planner")
    assert (
        len(deploys(env)) == 1
        and row["state"] == "running"
        and row["deployed_fp"] == fresh_fp(env, "planner")
    )


def test_a_queued_redeploy_leaves_an_agent_alone_that_was_stopped_meanwhile(env, monkeypatch):
    monkeypatch.setattr(occ_agents, "WAIT_POLL_S", 0.1)

    async def scenario():
        planner = (await acquire(env, "planner", "run-a"))[0]
        await acquire(env, "coder", "run-c")  # stays in flight: never the one stopped for another
        await settle()
        env.store.agents[env.store.row("planner")["id"]]["deployed_fp"] = "old"
        env.occ.requests.clear()
        redeploy = asyncio.create_task(occ_agents._redeploy(WS, "planner"))
        await asyncio.sleep(0.02)  # it waits for run-a
        await occ_agents.release(planner, "run-a")
        await acquire(env, "tester", "run-t")  # a third agent: planner is stopped for it
        await redeploy
        return await occ_agents.slots()

    assert run(scenario) == {"max": 2, "running": 2}
    assert env.store.row("planner")["state"] == "stopped" and deploys(env) == [agent(env, "tester")]
    assert env.occ.pods == {agent(env, "coder"), agent(env, "tester")}, "never a third pod"


# ---- SL-5: the stop after a failed deploy did not reach OCC ----
def test_a_failed_deploy_whose_stop_failed_keeps_its_slot_until_the_stop_got_through(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_deploy_wait_s", 0.05)

    async def scenario():
        env.occ.fail_next_deploy = BILLING
        env.occ.fail("POST", STOP, 503, "DEPENDENCY_UNAVAILABLE")
        with pytest.raises(models.ModelUnavailable, match="no credits left"):
            await acquire(env, "planner", "run-1")
        await settle()
        first = await occ_agents.slots(), set(env.occ.pods), await occ_agents.status(WS)
        await acquire(env, "coder", "run-2")
        with pytest.raises(models.ModelUnavailable, match="all agent slots are busy"):
            await acquire(env, "tester", "run-3")  # the failed pod still holds memory: no third pod
        pods = len(env.occ.pods)
        assert await occ_agents.stop_idle() == [], "the idle loop sends the stop again"
        return first, pods, await occ_agents.slots()

    (slots, pods, status), most, after = run(scenario)
    planner = env.store.row("planner")
    assert slots == {"max": 2, "running": 1} and pods == {planner["agent_id"]} and most == 2
    assert after == {"max": 2, "running": 1} and env.occ.pods == {agent(env, "coder")}
    assert planner["state"] == "failed" and planner["error"] == occ_deploy.error_of(
        BILLING
    ), "the mark is gone"
    shown = next(i for i in status if i["key"] == "planner")
    assert shown["state"] == "failed" and "pod" not in shown["error"] and "no credits left" in shown["reason"]


def test_a_sync_also_sends_the_stop_of_a_failed_deploy_again(env):
    async def scenario():
        env.occ.fail_next_deploy = BILLING
        env.occ.fail("POST", STOP, 503, "DEPENDENCY_UNAVAILABLE")
        with pytest.raises(models.ModelUnavailable):
            await acquire(env, "planner")
        await settle()
        assert occ_deploy.stuck(env.store.row("planner"))
        await occ_sync.sync_workspace(WS)

    run(scenario)
    assert not occ_deploy.stuck(env.store.row("planner")) and env.occ.pods == set()
    assert env.store.row("planner")["state"] == "failed" and run(occ_agents.slots)["running"] == 0


# ---- SL-6: an LRU stop that is cancelled ----
def test_a_stop_cut_by_a_cancel_keeps_the_agents_slot(env, monkeypatch):
    real_post = occ.Occ.post

    async def scenario():
        await warm(env, "planner", "coder")
        on_the_wire = asyncio.Event()

        async def post(self, path, body=None):
            if path.endswith("/stop"):
                on_the_wire.set()
                await asyncio.sleep(10)
            return await real_post(self, path, body)

        monkeypatch.setattr(occ.Occ, "post", post)
        task = asyncio.create_task(acquire(env, "tester", "run-3"))
        await on_the_wire.wait()
        task.cancel()  # the person pressed Stop, or oce-svc reloads
        await asyncio.gather(task, return_exceptions=True)
        monkeypatch.setattr(occ.Occ, "post", real_post)
        return await occ_agents.slots(), await occ_agents.in_flight(agent(env, "tester"))

    assert run(scenario) == ({"max": 2, "running": 2}, 0)
    assert [env.store.row(k)["state"] for k in ("planner", "coder", "tester")] == [
        "running",
        "running",
        "stopped",
    ]
    assert len(env.occ.pods) == 2, "the row says what OCC still runs"


# ---- SL-7: the values change while a run waits for a slot ----
def test_a_run_that_waited_for_a_slot_deploys_on_the_values_of_that_moment(env):
    async def scenario():
        planner = (await acquire(env, "planner", "run-1"))[0]
        await acquire(env, "coder", "run-2")
        waiting = asyncio.create_task(acquire(env, "tester", "run-3"))
        await asyncio.sleep(0.03)  # both slots are busy: it waits
        env.store.registry["tester"]["name"] = "Tester 2"  # an admin renames the agent meanwhile
        await occ_sync.sync_workspace(WS)
        await occ_agents.release(planner, "run-1")
        return await waiting

    got = run(scenario)
    row = env.store.row("tester")
    assert row["deployed_fp"] == fresh_fp(env, "tester"), "marked with the values OCC deployed"
    assert deploys(env).count(got[0]) == 1, "so no second deploy under the run"


def test_a_run_that_waited_for_the_slots_lock_deploys_on_the_values_of_that_moment(env):
    async def scenario():
        async with occ_locks.lock(occ_agents.SLOTS_LOCK, 0, 30):  # another deploy or stop is being placed
            waiting = asyncio.create_task(acquire(env, "planner"))
            await asyncio.sleep(0.03)
            env.store.registry["planner"]["name"] = "Planner 2"
            await occ_sync.sync_workspace(WS)
        return await waiting

    got = run(scenario)
    assert env.store.row("planner")["deployed_fp"] == fresh_fp(env, "planner") and deploys(env) == [got[0]]


# ---- SL-9: a lease that Redis lost under a live run ----
def test_a_lease_that_redis_lost_is_written_again_and_a_released_one_is_not(env, monkeypatch):
    monkeypatch.setattr(occ_locks, "LEASE_RENEW_S", 0.01)

    async def scenario():
        await occ_locks.hold("agt_x", "run-1")
        beat = occ_locks._leases[("agt_x", "run-1")]
        env.redis.data.pop(occ_locks._busy("agt_x"))  # Redis was restarted, or the machine slept past the TTL
        await asyncio.sleep(0.05)
        back = await occ_locks.in_flight("agt_x")
        occ_locks._leases.pop(("agt_x", "run-1"))  # `unhold` took it out; its renewal is on its last round
        await env.redis.zrem(occ_locks._busy("agt_x"), "run-1")
        await asyncio.sleep(0.05)
        return back, await occ_locks.in_flight("agt_x"), beat.done()

    assert run(scenario) == (1, 0, True), "back while the run lives; never back after its release"


# ---- STALE-AGENT-WRONG-MODEL: a running Agent on old values ----
def test_a_running_agent_on_an_old_model_is_deployed_again_before_the_run_uses_it(env, monkeypatch):
    monkeypatch.setattr(occ_agents, "DEBOUNCE_S", 0.05)
    told = []

    async def scenario():
        first = await acquire(env, "coder", "run-1")
        await occ_agents.release(first[0], "run-1")
        env.answer({**CONF, "models": [CONF["models"][0]]})  # the admin switches gpt-c off
        second = await acquire(env, "coder", "run-2", on_deploy=lambda *a: told.append(a))
        before = len(deploys(env))
        await asyncio.sleep(0.15)  # the background queue runs now: it finds nothing left to do
        return first, second, before

    first, second, before = run(scenario)
    row = env.store.row("coder")
    assert first[1] == "gpt-c" and second[1:3] == ("gpt-a", "medium")
    assert second[3] != first[3] and second[3] == row["deployed_revision_id"], "a new revision, on gpt-a"
    assert before == 2 == len(deploys(env)) and told == [("gpt-a", "medium", "starting")]
    assert row["state"] == "running" and row["deployed_fp"] == fresh_fp(env, "coder")


def test_a_running_agent_on_old_values_is_not_redeployed_under_another_run(env, monkeypatch):
    monkeypatch.setattr(occ_agents, "DEBOUNCE_S", 0.02)
    monkeypatch.setattr(occ_agents, "WAIT_POLL_S", 0.01)

    async def scenario():
        first = await acquire(env, "coder", "run-1")  # stays in flight
        env.answer({**CONF, "models": [CONF["models"][0]]})
        second = await acquire(env, "coder", "run-2")
        await asyncio.sleep(0.1)
        during = len(deploys(env)), second[3] == first[3]
        await occ_agents.release(first[0], "run-1")
        await occ_agents.release(second[0], "run-2")
        return during

    assert run(scenario) == (1, True), "used as it is while run-1 is on it"
    assert len(deploys(env)) == 2 and env.store.row("coder")["deployed_fp"] == fresh_fp(env, "coder")


def test_a_redeploy_before_a_run_is_marked_with_the_values_of_that_moment(env):
    async def scenario():
        await warm(env, "planner")
        env.store.agents[env.store.row("planner")["id"]]["deployed_fp"] = "old"  # the key changed since
        async with occ_locks.lock(occ_agents.SLOTS_LOCK, 0, 30):  # another deploy or stop is being placed
            waiting = asyncio.create_task(acquire(env, "planner"))
            await asyncio.sleep(0.03)
            env.store.registry["planner"]["name"] = "Planner 2"  # and an admin renames the agent meanwhile
            await occ_sync.sync_workspace(WS)
        return await waiting

    got = run(scenario)
    assert env.store.row("planner")["deployed_fp"] == fresh_fp(env, "planner") and deploys(env) == [got[0]]


def test_a_run_that_got_on_the_agent_first_keeps_it_from_a_redeploy_before_another_run(env):
    async def scenario():
        await warm(env, "planner")
        row = env.store.row("planner")
        env.store.agents[row["id"]]["deployed_fp"] = "old"
        async with occ_locks.lock(occ_agents.SLOTS_LOCK, 0, 30):
            waiting = asyncio.create_task(acquire(env, "planner", "run-2"))  # alone on it: it will redeploy
            await asyncio.sleep(0.03)
            await occ_locks.hold(row["agent_id"], "run-1")  # another worker's run takes the Agent as it is
        got = await waiting
        await occ_locks.unhold(row["agent_id"], "run-1")
        return got, row["deployed_revision_id"]

    got, revision = run(scenario)
    row = env.store.row("planner")
    assert deploys(env) == [] and got[3] == revision, "used as it is: no deploy under run-1"
    assert row["state"] == "running" and row["deployed_fp"] == "old", "the background redeploy still sees it"
