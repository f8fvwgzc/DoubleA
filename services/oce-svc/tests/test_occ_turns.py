"""The OCE Agent slots are shared fairly (C2, utils/occ_slots.py): a run that waits gets a slot although every Agent
always has a run, the workspace with the fewest slots goes first, and without a waiter nothing is stopped."""

import asyncio
import contextlib

import pytest
from app.utils import models, occ, occ_agents, occ_locks, occ_slots, occ_sync

from .fake_store import occ_env, settle
from .test_occ_slots import CONF, STOP, WS

WS2, WS3 = "01a27ee6-dd07-7604-8665-5af59696ae02", "01a27ee6-dd07-7604-8665-5af59696ae03"


@pytest.fixture
def env(monkeypatch):
    e = occ_env(monkeypatch, CONF)
    for key, ws in (("a1", WS), ("a2", WS), ("a3", WS), ("b1", WS2), ("b2", WS2), ("c1", WS3)):
        e.store.add(key, ws)
    for ws in (WS, WS2, WS3):
        asyncio.run(occ_sync.sync_workspace(ws))
    monkeypatch.setattr(occ_slots, "TURN_S", 0.05)
    yield e
    occ.use_transport(None)


async def acquire(env, key: str, lease: str):
    agent = env.store.registry[key]
    ws = agent["workspace_id"]
    return await occ_agents.acquire(ws, await models.workspace_conf(ws), agent, lease)


@contextlib.asynccontextmanager
async def steady(env, *keys: str):
    """Runs of these agents that overlap: the next one starts before the last one ends. Yields how many each had."""
    count = dict.fromkeys(keys, 0)

    async def runs(key: str, n: int) -> None:
        while True:
            lease = f"{key}-{n}-{count[key]}"
            agent_id = (await acquire(env, key, lease))[0]
            count[key] += 1
            try:
                await asyncio.sleep(0.012)
            finally:
                await occ_agents.release(agent_id, lease)

    tasks = []
    for key in keys:
        for n in range(3):
            tasks.append(asyncio.create_task(runs(key, n)))
            await asyncio.sleep(0.004)
    try:
        yield count
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await settle()


def state(env) -> dict[str, str]:
    return {r["agent_key"]: r["state"] for r in env.store.agents.values()}


async def tickets(env) -> int:
    return await occ_locks.in_flight(occ_slots.WAITING)


def test_a_busy_namespace_does_not_keep_every_slot(env):
    async def go():
        async with steady(env, "a1", "a2") as count:
            await asyncio.sleep(0.05)
            for n in range(3):
                got = await asyncio.wait_for(acquire(env, "b1", f"b-{n}"), 2)
                await occ_agents.release(got[0], f"b-{n}")
            before = dict(count)
            await asyncio.sleep(0.4)
            assert all(count[key] > before[key] for key in count), "and it goes on itself"
        assert await tickets(env) == 0 and not occ_locks._leases, "nothing is left behind"

    asyncio.run(go())
    assert len(env.occ.pods) <= 2


def test_a_waiting_run_of_the_same_namespace_gets_its_turn_too(env):
    async def go():
        async with steady(env, "a1", "a2"):
            await asyncio.sleep(0.05)
            await asyncio.wait_for(acquire(env, "a3", "x"), 2)

    asyncio.run(go())


def test_one_slot_goes_round_and_every_deploy_serves_a_run(env, monkeypatch):
    monkeypatch.setattr(occ_agents.settings(), "oce_max_running_agents", 1)

    async def go():
        async with steady(env, "a1", "b1", "c1") as count:
            await asyncio.sleep(1.2)
            return dict(count)

    count = asyncio.run(go())
    deploys = [
        r["path"].split("/")[4] for r in env.occ.calls("POST", r"/namespaces/[^/]+/agents/[^/]+/deploy")
    ]
    assert min(count.values()) >= 3 and len(deploys) <= sum(count.values()), (count, len(deploys))


def test_a_second_agent_does_not_take_the_only_slot_of_another_namespace(env):
    async def go():
        async with steady(env, "a1", "b1") as count:
            await asyncio.sleep(0.05)
            await asyncio.wait_for(acquire(env, "a2", "x"), 2)  # stays in flight
            assert state(env)["b1"] == "running" and state(env)["a1"] != "running"
            before = count["b1"]
            await asyncio.sleep(0.2)
            assert state(env)["b1"] == "running" and count["b1"] > before, "a1 waits for a2, not for b1"

    asyncio.run(go())


def test_the_next_slot_goes_to_the_namespace_that_has_none(env):
    async def go():
        a1 = (await acquire(env, "a1", "1"))[0]
        await acquire(env, "a2", "2")
        first = asyncio.create_task(acquire(env, "a3", "3"))
        await asyncio.sleep(0.02)
        second = asyncio.create_task(acquire(env, "b1", "4"))
        await asyncio.sleep(0.02)
        behind = {t.agent_key: await occ_slots.behind(t) for t in await occ_slots._tickets()}
        assert behind == {"a3": True, "b1": False}, "whoever looks first"
        await occ_agents.release(a1, "1")
        await asyncio.wait_for(second, 2)
        assert not first.done()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        assert await tickets(env) == 0
        await settle()

    asyncio.run(go())


def test_an_agent_that_does_not_get_empty_does_not_hold_up_the_one_that_waits(env):
    """A run on a1 waits for a person, for an hour if it must: then a2 is the one that gets empty."""

    async def go():
        await acquire(env, "a1", "paused")
        async with steady(env, "a2"):
            await asyncio.wait_for(acquire(env, "b1", "x"), 2)
            assert state(env)["a1"] == state(env)["b1"] == "running"

    asyncio.run(go())


def test_nobody_waits_nothing_is_stopped(env):
    async def go():
        async with steady(env, "a1", "a2"):
            await asyncio.sleep(0.3)

    asyncio.run(go())
    assert env.occ.calls("POST", STOP) == []
    assert len(env.occ.calls("POST", r"/namespaces/[^/]+/agents/[^/]+/deploy")) == 2


def test_a_run_that_is_stopped_while_it_gives_its_ticket_back_leaves_no_lease(env, monkeypatch):
    async def go():
        inside, real = asyncio.Event(), occ_slots.leave

        async def leave(ticket):
            if not inside.is_set():
                inside.set()
                await asyncio.sleep(5)
            await real(ticket)

        monkeypatch.setattr(occ_slots, "leave", leave)
        task = asyncio.create_task(acquire(env, "a1", "1"))
        await asyncio.wait_for(inside.wait(), 2)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await settle()
        return await occ_locks.in_flight(env.store.row("a1")["agent_id"])

    assert asyncio.run(go()) == 0 and not occ_locks._leases
