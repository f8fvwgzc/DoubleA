"""OCC deletes an Agent asynchronously (R90 review, FAKE-DELETE-IS-INSTANT): while it is `deleting` its name stays
taken and its Configuration stays referenced. FakeOcc behaves so, and the sync (utils/occ_sync.py, occ_ops.py)
waits the teardown out once, then says so and leaves the rest to the next sync. No network, no Postgres.
"""

import asyncio

import pytest
from app.utils import occ, occ_ops, occ_sync

from .fake_store import occ_env, settle

KEY = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0" * 2
WS = "01a27ee6-dd07-7604-8665-5af59696ae24"
CONF = {"api_key": KEY, "base_url": "https://api.openai.com/v1", "default_model": "gpt-a",
        "models": [{"id": "gpt-a", "efforts": ["low", "medium"], "default_effort": "medium"}]}  # fmt: skip
NS = r"/namespaces/[^/]+"
STILL = "the old Agent 'planner' is still being removed from OpenClaw Enterprise: try again in a minute"


@pytest.fixture(autouse=True)
def restore():
    yield
    occ.use_transport(None)


@pytest.fixture
def env(monkeypatch):
    e = occ_env(monkeypatch, CONF)
    e.store.add("planner", WS, name="Planner")
    e.store.add("coder", WS, name="Coder")
    return e


def run(coro_fn):
    async def main():
        out = await coro_fn()
        await settle()
        return out

    return asyncio.run(main())


def sync() -> dict:
    return run(lambda: occ_sync.sync_workspace(WS))


def named(env, name: str) -> list[dict]:
    return [a for a in env.occ.agents.values() if a["name"] == name]


def posts(env) -> int:
    return len(env.occ.calls("POST", NS + r"/agents"))


async def failure(call) -> occ.OccError:
    with pytest.raises(occ.OccError) as e:
        await call
    return e.value


# ---- the fake, like OCC ----
def test_a_deleted_agent_stays_listed_as_deleting_until_its_teardown_ended(env):
    sync()
    env.occ.teardown_gets = 2
    ns, row = env.store.ns[WS]["namespace_id"], env.store.row("planner")
    base, cfg = f"/namespaces/{ns}/agents", f"/namespaces/{ns}/configurations/{row['configuration_id']}"

    async def scenario():
        c = occ.client()
        await c.post(f"{base}/{row['agent_id']}/deploy", {"development": True})
        first = await c.delete(f"{base}/{row['agent_id']}")
        again = await c.delete(f"{base}/{row['agent_id']}")
        listed = [(a["name"], a["status"]) for a in await c.get(base)]
        body = {"name": "planner", "configurationId": row["configuration_id"]}
        refused = [await failure(c.post(base, body)), await failure(c.delete(cfg)),
                   await failure(c.post(f"{base}/{row['agent_id']}/deploy", {"development": True})),
                   await failure(c.patch(f"{base}/{row['agent_id']}", {"configurationId": row["configuration_id"]}))]  # fmt: skip
        stopped = await c.post(f"{base}/{row['agent_id']}/stop")
        seen = [(await c.get(f"{base}/{row['agent_id']}"))["status"] for _ in range(2)]
        gone = await failure(c.get(f"{base}/{row['agent_id']}"))
        return first, again, listed, refused, stopped, seen, gone, await c.delete(cfg)

    first, again, listed, refused, stopped, seen, gone, cfg_deleted = run(scenario)
    assert (
        first == again == stopped
        and first["status"] == "deleting"
        and first["desiredRuntimeState"] == "stopped"
    )
    assert ("planner", "deleting") in listed and [e.status for e in refused] == [409] * 4
    assert seen == ["deleting"] * 2 and gone.status == 404 and cfg_deleted is None
    assert env.occ.pods == set(), "its workload ends with the delete"
    assert [d["error"]["code"] for d in env.occ.deployments.values()] == ["REVISION_STOPPED"]


# ---- the sync ----
def test_an_agent_enabled_again_while_occ_still_deletes_the_old_one_is_made_after_it(env):
    sync()
    old = env.store.row("planner")["agent_id"]
    env.occ.teardown_gets = 3  # the teardown takes a few polls
    env.store.registry["planner"]["status"] = "disabled"
    sync()
    assert named(env, "planner") == [] and env.store.row("planner") is None
    env.store.registry["planner"]["status"] = "active"
    res = sync()
    new = env.store.row("planner")["agent_id"]
    assert res["errors"] == {} and [a["key"] for a in res["agents"]] == ["coder", "planner"]
    assert new != old and [a["status"] for a in named(env, "planner")] == ["active"]


def test_a_teardown_slower_than_the_wait_is_said_once_and_the_next_sync_makes_the_agent(env, monkeypatch):
    sync()
    monkeypatch.setattr(occ_ops, "GONE_S", 0.03)
    monkeypatch.setattr(occ_ops, "POLL_S", 0.005)
    env.occ.teardown_gets = None  # OCC's teardown hangs
    env.store.registry["planner"]["status"] = "disabled"
    assert sync()["errors"] == {}
    left = env.store.row("planner")
    assert left["agent_id"] is None and left["configuration_id"], "its Configuration is still referenced"
    assert [a["status"] for a in named(env, "planner")] == ["deleting"]

    env.store.registry["planner"]["status"] = "active"  # enabled again (or a proposal with the same key)
    env.occ.requests.clear()
    res = sync()
    assert res["errors"] == {"planner": STILL} and "error" not in res, "a reason a person can read"
    assert [a["key"] for a in res["agents"]] == ["coder"], "the other agent is still synced"
    assert posts(env) == 0, "one wait, and no POST that OCC would refuse after a second one"

    env.occ.finish_delete()
    res = sync()
    assert res["errors"] == {} and [a["key"] for a in res["agents"]] == ["coder", "planner"]
    assert [a["status"] for a in named(env, "planner")] == ["active"]
    assert env.store.row("planner")["agent_id"] == named(env, "planner")[0]["id"]


def test_create_does_not_post_twice_for_a_name_that_stays_taken(env, monkeypatch):
    sync()
    monkeypatch.setattr(occ_ops, "GONE_S", 0.02)
    monkeypatch.setattr(occ_ops, "POLL_S", 0.005)
    env.occ.teardown_gets = None
    ns, row = env.store.ns[WS]["namespace_id"], env.store.row("planner")

    async def scenario():
        c = occ.client()
        await c.delete(
            f"/namespaces/{ns}/agents/{row['agent_id']}"
        )  # deleted between the listing and the POST
        env.occ.requests.clear()
        return await failure(
            occ_ops.create(c, ns, {"name": "planner", "configurationId": row["configuration_id"]})
        )

    e = run(scenario)
    assert (
        isinstance(e, occ_ops.Removing)
        and str(e) == STILL
        and (e.status, e.code) == (409, "RESOURCE_CONFLICT")
    )
    assert posts(env) == 1


# ---- a control namespace that is deleted ----
def test_a_sync_under_way_leaves_no_key_behind_for_a_deleted_workspace(env):
    """Made and deleted at once: the sync was still waiting for the new Namespace, then stored the key in it."""

    async def scenario():
        making = asyncio.create_task(occ_sync.sync_workspace(WS))
        while not env.occ.calls("POST", "/namespaces"):  # noqa: ASYNC110
            await asyncio.sleep(0)
        left = await occ_sync.leave(WS)
        await making
        return left, await occ_sync.sync_workspace(WS)  # one that waited for the lock all the time

    left, later = run(scenario)
    assert not left.get("error") and not left.get("busy") and not later.get("error")
    assert env.occ.sources == {} and env.occ.agents == {}
