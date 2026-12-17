"""The OCE sync repairs itself (R90, utils/occ_sync.py, occ_deploy.py, occ_ops.py): failed and orphaned deploys,
things deleted by hand in the Console, `align` with work-svc and the `reconcile` pass. Against FakeOcc +
in-memory store and Redis (tests/fake_store.py): no network, no Postgres.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from app.utils import models, occ, occ_agents, occ_deploy, occ_store, occ_sync
from app.utils.occ_resources import namespace_name
from sqlalchemy.dialects import postgresql

from .fake_occ import BILLING
from .fake_store import occ_env, settle, until

KEY, KEY2 = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2, "sk-proj-" + "Q1w2E3r4T5y6U7i8O9p0" * 2
WS, WS2 = "01a27ee6-dd07-7604-8665-5af59696ae24", "01a27ee6-dd07-7604-8665-5af59696ae99"
CONF = {"api_key": KEY, "base_url": "https://api.openai.com/v1", "default_model": "gpt-a",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"},
                   {"id": "gpt-c", "efforts": [], "default_effort": None}]}  # fmt: skip
NS = r"/namespaces/[^/]+"
OLD = datetime.now(UTC) - timedelta(minutes=10)  # older than align's grace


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


# ---- failures and repairs ----
def test_a_failed_redeploy_stays_failed_and_is_not_deployed_by_every_sync(env):
    """failed-redeploy-loop / SM-1: after a failed REdeploy OCC still says running and names the old revision."""
    sync()
    planner = run(lambda: use(env, "planner"))
    run(lambda: occ_agents.release(planner, "lease-1"))
    env.occ.fail(method="POST", path=NS + r"/agents/[^/]+/stop", status=503, code="DEPENDENCY_UNAVAILABLE")
    env.occ.fail_next_deploy = BILLING
    env.answer({**CONF, "api_key": KEY2})
    sync()  # redeploys the running Agent on the new key: it fails, and its stop does not reach OCC
    row = env.store.row("planner")
    assert row["state"] == "failed" and row["error"]["detail"] == "billing" and len(deploys(env)) == 2
    assert env.occ.agents[planner]["desiredRuntimeState"] == "running", "as OCC leaves it"
    assert env.occ.agents[planner]["activeRevisionId"] == row["deployed_revision_id"]
    for _ in range(3):
        assert sync()["deploying"] == []
        assert env.store.row("planner")["state"] == "failed"
    assert len(deploys(env)) == 2, "a failure is retried only when a run asks, not by every sync"
    assert env.occ.pods == set(), "and the next sync stopped what the failed deploy left running"


def test_a_namespace_deleted_in_the_console_is_made_again_under_the_next_name(env):
    """namespace-name-reserved: OCC keeps the deleted Namespace's name, so `dw-<ws>` answers 409 for good."""
    sync()
    old = env.store.ns[WS]["namespace_id"]
    env.occ.delete_namespace(old)
    res = sync()
    assert not res.get("error") and res["namespace"] != old
    assert env.occ.namespaces[res["namespace"]]["name"] == namespace_name(WS) + "-2"
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]
    assert env.store.row("planner")["state"] == "stopped" and list(env.occ.secrets.values()) == [KEY]
    env.store.ns.pop(WS)  # the row is lost too: the live Namespace is adopted, not a third one made
    env.store.agents.clear()
    assert sync()["namespace"] == res["namespace"] and len(env.occ.namespaces) == 1


def test_an_agent_deleted_in_the_console_is_made_again(env):
    sync()
    gone = env.store.row("planner")["agent_id"]
    del env.occ.agents[gone]
    assert sync()["changed"] is True
    assert env.store.row("planner")["agent_id"] not in (None, gone)
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]


def test_removing_an_agent_that_deploys_ends_its_deploy_task_quietly(env, monkeypatch):
    """SM-7 / deploy-polls-deleted-agent: no poll of a deleted Agent for 15 minutes, no half row at the end."""
    monkeypatch.setattr(occ_deploy, "POLL_S", 0.005)
    sync()
    env.occ.deploy_steps = ["queued"] * 500

    async def scenario():
        task = asyncio.create_task(use(env, "planner"))
        await until(lambda: deploys(env))
        planner = env.store.row("planner")["agent_id"]
        await occ_agents.release(planner, "lease-1")  # the run was stopped while it waited
        env.store.registry["planner"]["status"] = "disabled"
        await occ_sync.sync_workspace(WS)
        with pytest.raises(models.ModelUnavailable, match="removed from OpenClaw Enterprise"):
            await task
        return planner

    planner = run(scenario)
    assert planner not in env.occ.agents and env.store.row("planner") is None
    assert occ_deploy._deploys == {} and len(env.store.agents) == 1, "the row was not made again"


def test_a_deploy_left_by_a_dead_process_is_followed_to_its_end(env):
    """orphan-deploying-after-restart / SM-2: OCC finishes the deploy by itself; the next sync picks it up."""
    sync()
    env.occ.deploy_steps = ["queued"] * 3

    async def restart():
        task = asyncio.create_task(use(env, "planner"))
        await until(lambda: deploys(env))
        dying = [task, *occ_deploy._deploys.values()]  # the process dies mid-deploy
        for t in dying:
            t.cancel()
        await asyncio.gather(*dying, return_exceptions=True)
        occ_deploy._deploys.clear()

    asyncio.run(restart())
    assert env.store.row("planner")["state"] == "deploying"
    sync()  # the new process
    row = env.store.row("planner")
    assert (
        row["state"] == "running"
        and row["deployed_revision_id"] == env.occ.agents[row["agent_id"]]["activeRevisionId"]
    )
    assert len(deploys(env)) == 1, "followed, not deployed again"


def test_resume_at_start_follows_deploys_and_settles_a_mark_without_one(env, monkeypatch):
    monkeypatch.setattr(occ_deploy, "ADOPT_AFTER_S", 0)
    sync()
    row = env.store.row("planner")
    env.store.agents[row["id"]].update(state="deploying", deploy_requested_at=datetime.now(UTC))
    assert run(occ_deploy.resume) == 1  # the process died between the mark and the deploy request
    assert env.store.row("planner")["state"] == "stopped" and deploys(env) == []


# ---- align and reconcile ----
def test_align_makes_old_registry_rows_follow_work_svc_in_both_directions(env):
    reg = env.store.registry
    env.store.add("gone", WS, updated_at=OLD)  # work-svc never committed it
    env.store.add("off", WS, updated_at=OLD)  # inactive there
    env.store.add("back", WS, status="disabled", updated_at=OLD)  # its disable was never committed there
    env.store.add("homeless", None, updated_at=OLD)  # saved before R90
    env.store.add("young", WS)  # saved a moment ago: work-svc may still commit
    homes = [{"key": k, "workspace_id": WS, "user_id": None, "is_active": k != "off"}
             for k in ("planner", "coder", "off", "back", "homeless")]  # fmt: skip
    assert run(lambda: occ_sync.align(homes)) == 4
    assert {k: a["status"] for k, a in reg.items()} == {
        "planner": "active", "coder": "active", "gone": "disabled", "off": "disabled", "back": "active",
        "homeless": "active", "young": "active"}  # fmt: skip
    assert reg["homeless"]["workspace_id"] == WS and len(reg) == 7, "nothing is deleted"
    assert run(lambda: occ_sync.align(homes)) == 0


def test_align_measures_the_grace_with_the_database_clock(env, monkeypatch):
    """ALIGN-GRACE-TWO-CLOCKS: Postgres writes `updated_at`, so Postgres says how old a row is. A host clock that
    runs ahead of the database's (Docker after the Mac slept) must not end the grace of a row just saved."""
    ahead = datetime.now(UTC) + timedelta(minutes=10)
    monkeypatch.setattr(occ_deploy, "now", lambda: ahead)  # the oce-svc host's clock
    env.store.add("young", WS)  # saved a moment ago: work-svc has not committed its side yet
    env.store.add("gone", WS, updated_at=OLD)
    homes = [{"key": k, "workspace_id": WS, "user_id": None, "is_active": True} for k in ("planner", "coder")]
    rows = {r["key"]: r["age_s"] for r in run(env.store.registry_rows)}
    assert rows["young"] < 5 and rows["gone"] > occ_sync.GRACE_S
    assert run(lambda: occ_sync.align(homes)) == 1
    assert (
        env.store.registry["young"]["status"] == "active"
        and env.store.registry["gone"]["status"] == "disabled"
    )
    sql = str(occ_store.registry_query().compile(dialect=postgresql.dialect()))
    assert "EXTRACT(epoch FROM now() - oce.agents.updated_at)" in sql, "the age comes from Postgres"


def test_reconcile_changes_nothing_while_work_svc_does_not_answer(env):
    env.store.add("gone", WS, updated_at=OLD)
    env.homes = OSError("work-svc down")
    assert run(occ_sync.reconcile) is True
    assert env.store.registry["gone"]["status"] == "active" and env.occ.requests == []
    env.homes = {"error": "not a list"}
    assert run(occ_sync.reconcile) is True and env.occ.requests == []


def test_reconcile_removes_an_agent_work_svc_never_saved_and_makes_the_others(env):
    env.store.add("gone", WS, updated_at=OLD)
    sync()
    assert len(env.occ.agents) == 3
    env.homes = [
        {"key": k, "workspace_id": WS, "user_id": None, "is_active": True} for k in ("planner", "coder")
    ]
    env.store.add("helper", WS2, name="Helper")  # another workspace with an agent and no Namespace row yet
    env.homes.append({"key": "helper", "workspace_id": WS2, "user_id": None, "is_active": True})
    assert run(occ_sync.reconcile) is False
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "helper", "planner"]
    assert env.store.registry["gone"]["status"] == "disabled" and WS2 in env.store.ns
    assert env.work_calls.count("agents.home") == 1, "asked once per pass"


def test_reconcile_clears_the_old_shared_env_namespace_and_forgets_its_row(env):
    async def old_world():
        c = occ.client()
        ns = await c.post("/namespaces", {"name": "dw-env"})
        await c.get(f"/namespaces/{ns['id']}")
        base = f"/namespaces/{ns['id']}"
        cs = await c.post(f"{base}/credential-sources", {"name": "openai", "type": "static", "secret": KEY})
        cfg = await c.post(f"{base}/configurations", {"kind": "agent", "values": {}})
        await c.post(f"{base}/agents", {"name": "dw-gpt-a-medium", "configurationId": cfg["id"],
                                        "credentialSources": [{"sourceId": cs["id"]}]})  # fmt: skip
        await env.store.save_ns("env", namespace_id=ns["id"], credential_source_id=cs["id"], key_fp="x")
        return ns["id"]

    env_ns = run(old_world)
    assert run(occ_sync.reconcile) is False
    assert "env" not in env.store.ns and env_ns in env.occ.namespaces, "the empty Namespace stays in OCE"
    assert all(a["namespaceId"] != env_ns for a in env.occ.agents.values())
    assert all(
        x["namespaceId"] != env_ns for x in [*env.occ.sources.values(), *env.occ.configurations.values()]
    )
    assert sorted(a["name"] for a in env.occ.agents.values()) == ["coder", "planner"]


def test_reconcile_never_touches_a_dw_namespace_this_database_does_not_know(env):
    """SM-11: another DoubleA stack on the same OCC keeps its Namespace, Agents and key."""

    async def other_stack():
        c = occ.client()
        ns = await c.post("/namespaces", {"name": namespace_name(WS2)})
        await c.get(f"/namespaces/{ns['id']}")
        base = f"/namespaces/{ns['id']}"
        cs = await c.post(f"{base}/credential-sources", {"name": "openai", "type": "static", "secret": KEY2})
        cfg = await c.post(f"{base}/configurations", {"kind": "agent", "values": {}})
        await c.post(f"{base}/agents", {"name": "theirs", "configurationId": cfg["id"],
                                        "credentialSources": [{"sourceId": cs["id"]}]})  # fmt: skip
        return ns["id"], cs["id"]

    ns_id, cs_id = run(other_stack)
    assert run(occ_sync.reconcile) is False
    assert WS2 not in env.store.ns and env.occ.secrets[cs_id] == KEY2
    assert [a["name"] for a in env.occ.agents.values() if a["namespaceId"] == ns_id] == ["theirs"]


def test_one_workspace_with_unreadable_settings_does_not_stop_the_others(env):
    """SM-10: the pass goes on; only OCC being down ends it."""
    env.store.add("helper", WS2, name="Helper")
    first, second = sorted((WS, WS2))
    env.answer(lambda: OSError("cannot decrypt") if env.params.get("workspace_id") == first else CONF)
    assert run(occ_sync.reconcile) is False, "one failed, one synced: not down"
    assert second in env.store.ns and first not in env.store.ns
    env.answer(OSError("work-svc cannot read any secret"))
    assert run(occ_sync.reconcile) is True, "every workspace failed: try again soon"
    env.answer(CONF)
    env.occ.down = True
    assert run(occ_sync.reconcile) is True


def test_reconcile_loop_backs_off_while_down(env, monkeypatch):
    answers, slept = iter([True, True, True, True, False, True]), []

    async def sleep(s):
        slept.append(s)
        if len(slept) > 6:
            raise asyncio.CancelledError

    async def reconcile():
        return next(answers)

    monkeypatch.setattr(occ_sync, "reconcile", reconcile)
    monkeypatch.setattr(occ_sync.asyncio, "sleep", sleep)
    monkeypatch.setattr(occ_sync.settings(), "oce_reconcile_s", 30)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(occ_sync.reconcile_loop())
    assert slept == [5, 5, 10, 20, 30, 30, 5]
