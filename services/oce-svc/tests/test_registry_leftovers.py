"""The agent registry after a create that failed half-way, and two saves at once (features/registry.py, R90).

A create that fails in work-svc after oce-svc took it leaves a registry row no agent has: work-svc rolled its
`users` row back and only disabled the row here. `agents.upsert {new: true}` (work-svc has just made the `users`
row, so no agent had the key) takes nothing over from such a row.

The registry, OCE and the helpers are the in-memory ones of tests/test_registry.py.
"""

import asyncio

import pytest
from app.features import registry
from doublea_common.jsonrpc import RpcError

from . import test_registry as base
from .test_registry import OTHER_WS, PLANNER, WS, disable, upsert

base_env = base.env  # the fixture of tests/test_registry.py, under another name


@pytest.fixture
def env(base_env, monkeypatch):
    async def _older(_db, key, version):
        return [v for v in base_env.db.versions if v.agent_key == key and v.version < version]

    monkeypatch.setattr(registry, "_older", _older)
    return base_env


def refused(code: int, agent: dict, ws: str = WS, **kw) -> RpcError:
    with pytest.raises(RpcError) as e:
        upsert(agent, ws, **kw)
    assert e.value.code == code
    return e.value


def leftover(env, ws: str = WS) -> None:
    """An admin's create of `planner` (may design agents, own model) that work-svc could not finish: `_undo`
    disabled the row, and no `users` row has the key."""
    upsert({**PLANNER, "model": "gpt-a", "effort": "low", "can_propose_agents": True}, ws, created_by="admin")
    disable("planner", ws)


def fields(env) -> tuple:
    a = env.db.agents["planner"]
    return str(a.workspace_id), a.status, a.model, a.effort, a.can_propose_agents


def test_a_new_agent_takes_nothing_from_a_leftover_row(env):
    """GHOST-REGISTRY-ROW: before, a team owner's new `planner` kept the leftover's "May design new agents",
    model and effort, because fields that are not sent keep the stored value."""
    leftover(env)
    out = upsert({**PLANNER, "name": "Planner 2"}, new=True, created_by="owner")  # no flag, model or effort
    assert fields(env) == (WS, "active", None, None, False) and out["can_propose_agents"] is False
    assert out["oce"]["synced"] is True and out["name"] == "Planner 2"
    disable("planner")
    upsert({**PLANNER, "model": "gpt-b", "effort": "high", "can_propose_agents": True}, new=True)
    assert fields(env) == (WS, "active", "gpt-b", "high", True), "what is sent is taken"
    disable("planner")
    upsert({**PLANNER, "can_propose_agents": None, "model": None}, new=True)  # null: not allowed to set it
    assert fields(env) == (WS, "active", None, None, False)


def test_an_active_leftover_gives_a_new_agent_nothing_either(env):
    """The disable of `_undo` can fail too: then the leftover is still active."""
    upsert({**PLANNER, "model": "gpt-a", "can_propose_agents": True})
    upsert(PLANNER, new=True)
    assert fields(env) == (WS, "active", None, None, False)


def test_enabling_an_agent_again_keeps_its_values(env):
    """Not `new`: the agent's `users` row was there, so this is the same agent."""
    leftover(env)
    upsert(PLANNER)
    assert fields(env) == (WS, "active", "gpt-a", "low", True)


def test_a_leftover_of_another_workspace_does_not_hold_the_key(env):
    """KEY-BURNED-AFTER-FAILED-CREATE: before, the key answered -32009 "used in another workspace" for good,
    though no agent had it and nobody could see or delete the row."""
    leftover(env, OTHER_WS)
    theirs = env.db.versions[0]
    assert "another workspace" in refused(-32009, PLANNER).message, "an edit (not new) is still refused"
    assert fields(env)[:2] == (OTHER_WS, "disabled") and env.db.versions == [theirs]
    out = upsert({**PLANNER, "instructions": "Plan our week."}, new=True, created_by="u2")
    assert fields(env) == (WS, "active", None, None, False) and out["oce"]["agent_id"] == "agt_planner"
    (mine,) = env.db.versions
    assert (mine.created_by, mine.version, out["prompt"]["version"]) == ("u2", 2, 2)
    assert "Plan our week." in mine.body, "the other workspace's prompt versions are gone: we never read them"
    assert env.synced[-1] == (WS, ["planner"])


def test_the_same_prompt_as_the_leftover_still_makes_our_own_version(env):
    leftover(env, OTHER_WS)
    out = upsert(PLANNER, new=True, created_by="u2")  # the same text as the leftover's version 1
    assert [(v.version, v.created_by) for v in env.db.versions] == [(2, "u2")]
    assert out["prompt"]["version"] == 2


def test_an_active_agent_of_another_workspace_is_never_taken(env):
    upsert({**PLANNER, "can_propose_agents": True}, OTHER_WS)
    e = refused(-32009, {**PLANNER, "name": "Mine now"}, new=True)
    assert e.message == "the agent key 'planner' is used in another workspace: choose another key"
    assert fields(env) == (OTHER_WS, "active", None, None, True)
    assert env.db.agents["planner"].name == "Planner"
    assert len(env.synced) == 1 and len(env.db.versions) == 1, "nothing written, no sync"


def test_a_taken_leftover_that_oce_refuses_is_put_back_whole(env):
    leftover(env, OTHER_WS)
    env.oce = {"error": base.NOT_REACHABLE, "down": True, "agents": []}
    e = refused(-32013, {**PLANNER, "instructions": "Plan our week."}, new=True)
    assert e.message == f"{base.NOT_REACHABLE}: the agent was not created"
    assert fields(env) == (OTHER_WS, "disabled", "gpt-a", "low", True)
    kept = [(v.version, v.created_by) for v in env.db.versions]
    assert kept == [(1, "admin")], "their version stays, ours is gone"


def test_new_must_be_a_boolean(env):
    assert refused(-32602, PLANNER, new="yes").message == "new must be true or false"
    assert env.db.agents == {}
    upsert(PLANNER, new=None)  # null is "not sent"
    assert fields(env)[:2] == (WS, "active")


# ---------- two saves of one agent at the same time ----------
def row_locks(env, monkeypatch) -> None:
    """Make the in-memory Db behave like Postgres here: `get(..., with_for_update=True)` holds the row until the
    commit, and another save can run between two statements of a save."""
    db, lock, owners = env.db, asyncio.Lock(), set()
    get, commit = db.get, db.commit

    async def locked_get(model, key, with_for_update=False):
        if with_for_update:
            await lock.acquire()
            owners.add(asyncio.current_task())
        return await get(model, key)

    async def unlocking_commit():
        await commit()
        if asyncio.current_task() in owners:
            owners.discard(asyncio.current_task())
            lock.release()

    async def _last_version(_db, key):
        last = max((v.version for v in db.versions if v.agent_key == key), default=0)
        await asyncio.sleep(0)  # another save runs here: between this read and the insert
        return last

    db.get, db.commit = locked_get, unlocking_commit
    monkeypatch.setattr(registry, "_last_version", _last_version)


def together(*agents: dict) -> list[dict]:
    async def go():
        return await asyncio.gather(*(registry.agents_upsert(a, WS) for a in agents))

    return asyncio.run(go())


def test_two_edits_at_once_make_two_prompt_versions(env, monkeypatch):
    """CONCURRENT-EDITS-502: before, both read the same last version and both inserted version 2: the second
    commit broke UNIQUE (agent_key, version) and the browser got 502 with SQLAlchemy's text."""
    upsert(PLANNER)
    row_locks(env, monkeypatch)
    edits = [{**PLANNER, "instructions": f"Plan the {what}."} for what in ("week", "month")]
    week, month = together(*edits)
    assert sorted(v.version for v in env.db.versions) == [1, 2, 3], "no version twice"
    assert (week["prompt"]["version"], month["prompt"]["version"]) == (2, 3)
    assert env.db.agents["planner"].prompt_version == 3


def test_a_double_submit_makes_one_prompt_version(env, monkeypatch):
    upsert(PLANNER)
    row_locks(env, monkeypatch)
    edit = {**PLANNER, "instructions": "Plan the week."}
    first, second = together(edit, dict(edit))
    assert sorted(v.version for v in env.db.versions) == [1, 2]
    assert first["prompt"]["version"] == second["prompt"]["version"] == 2, "the second found the same text"
