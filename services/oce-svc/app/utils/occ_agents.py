"""OCE Agents at run time (R90, docs/oce.md): which Agent a run talks to, deploys, stops.

Every active DoubleA agent has its own Agent in OCE (utils/occ_sync.py makes it, stopped). A running Agent is one
Gateway pod, so at most OCE_MAX_RUNNING_AGENTS run at once, over every workspace (a "slot" each).

- `acquire` gives a run its agent's Agent: running → use it; a free slot → deploy it and wait; no free slot → stop
  the running Agent unused longest that has no run in flight, then deploy; every slot busy → look again every
  SLOT_POLL_S. Slot wait and deploy wait together last OCE_DEPLOY_WAIT_S at most, then the run is refused. A run
  never moves to another agent's Agent. An Agent that runs on old values or an old key (a model, effort or key
  change that was not deployed yet) is deployed again before the run uses it, unless another run is on it.
  The slots are shared fairly between the workspaces: utils/occ_slots.py.
- Runs in flight: a lease per run on its Agent (utils/occ_locks.py). A stop, an LRU stop or a redeploy never
  starts while an Agent has one (a redeploy waits at most BUSY_WAIT_S). `release` ends the lease.
- A failed deploy (for example the startup model check: no OpenAI credits) is stopped at once and retried at most
  once per RETRY_FAILED_S; inside that window runs get the reason. A retry on the same key and values never stops
  another Agent to get a slot. When that stop did not reach OCC the row keeps its slot, and the idle loop tries
  the stop again.
- `schedule` is the background queue per workspace (debounced): redeploys of running Agents on old values or an
  old key after a settings change, and a new sync once runs in flight on a removed Agent ended. Nothing is
  deployed before a run needs it.
- `idle_loop` stops Agents unused for OCE_AGENT_IDLE_S. Every agent the same: none is kept warm.
"""

import asyncio
import inspect
import logging
import time
from collections.abc import Callable, Iterable

from doublea_common import non_agentic

from ..config import settings
from . import models, occ, occ_slots
from . import occ_deploy as deploy
from . import occ_store as store
from .occ_locks import Busy, drop_leases, hold, in_flight, lock, unhold
from .occ_resources import agent_values, conf_fp, deploy_fp, key_fp, reason
from .redis import k
lazy from . import occ_sync

log = logging.getLogger("oce.occ_agents")
__all__ = ["Busy", "acquire", "in_flight", "lock", "release", "schedule", "slots", "status", "stop_idle"]
BUSY_WAIT_S = 120.0  # a redeploy waits this long for runs in flight, then goes ahead
DEBOUNCE_S = 5.0  # quick settings saves in a row deploy once
WAIT_POLL_S = 1.0  # waiting for runs in flight to end
SLOT_POLL_S = 2.0  # a run that found every slot busy looks again this often
RETRY_FAILED_S = 60.0
IDLE_EVERY_S = 60.0
LOCK_WAIT_S = 30.0
LOCK_TTL_S = 30.0  # renewed while held (an OCC stop inside it may take as long)
SYNC_WAIT_S = 30.0
SLOTS_LOCK = k("occ", "lock", "slots")
SLOTS_BUSY = "all agent slots are busy: try again"
STARTING = "the agent is still starting in OpenClaw Enterprise: try again in a minute"
LOCK_BUSY = "OpenClaw Enterprise is busy with another change: try again"
NOT_YET = "the agent is not in OpenClaw Enterprise yet: try again"
REMOVED = "the agent was removed from OpenClaw Enterprise: try again"
# why a run is refused now, before its agent got anything, and may not be soon: a task then waits (task_engine.py)
NOT_NOW = {SLOTS_BUSY, STARTING, LOCK_BUSY, NOT_YET, REMOVED, models.UNAVAILABLE, occ.NOT_REACHABLE}


def away(status: int) -> models.ModelUnavailable:
    """What OCE's 404 or 503 for an agent means to its run: it was removed, or it is stopped or starting."""
    return models.ModelUnavailable(STARTING if status == 503 else REMOVED)


ABSENT = "not made yet: OpenClaw Enterprise gets it at the next sync"
_deploys = deploy._deploys  # agent_id → this process's deploy task (kept in utils/occ_deploy.py)
_queue: dict[str, set[str]] = {}  # ws_key → agent keys to redeploy in the background
_waits: dict[str, set[str]] = {}  # ws_key → Agent ids whose runs must end before the next sync
_drains: dict[str, asyncio.Task] = {}


async def release(agent_id: str, lease: str) -> None:
    """The run ended: its lease goes, and the Agent counts as used now (idle stop, LRU)."""
    await unhold(agent_id, lease)
    try:
        await store.touch(agent_id)
    except Exception as e:  # noqa: BLE001  (only the idle clock is off)
        log.warning("last_used_at of %s not saved: %s", agent_id, type(e).__name__)


# ---- stop and slots ----
async def _stop(row: dict) -> bool:
    """Stop a running Agent unless a run is in flight on it (checked after marking it, so a run that takes it
    meanwhile sees `stopped` and deploys it again). True only when OCC took the stop, or the Agent was already
    stopped or gone: on any other answer the pod may still run, so the row keeps its state and its slot."""
    if await store.update_agent(row["id"], state="stopped") is None:
        return True  # removed by a sync meanwhile: its Agent is gone with it
    try:
        ns = await store.get_ns(row["ws_key"])
        if ns is None or await in_flight(row["agent_id"]):
            await store.update_agent(row["id"], state=row["state"])
            return False
        try:
            await occ.client().post(f"/namespaces/{ns['namespace_id']}/agents/{row['agent_id']}/stop")
        except occ.OccError as e:
            if e.status not in (404, 409):
                log.warning("stopping %s: %s", row["agent_id"], e)
                await store.update_agent(row["id"], state=row["state"])
                return False
    except BaseException:
        # cancelled (the run was stopped, oce-svc reloads) or Redis failed: the pod may still run, so the row
        # keeps its state and its slot (if OCC did take the stop, the next sync says so)
        await asyncio.shield(store.update_agent(row["id"], state=row["state"]))
        raise
    log.info("stopped %s %s", row["ws_key"], row["agent_key"])
    return True


async def _renew(row: dict) -> bool:
    """A run found its Agent running on old values or an old key, with no other run on it: deploy it again now,
    under the slots lock like every deploy, marked with the values and key of that moment. False: nothing was
    started, look again (the row changed meanwhile, or another run got on the Agent: never redeployed under it).
    """
    async with lock(SLOTS_LOCK, LOCK_WAIT_S, LOCK_TTL_S):
        cur, ns = await store.get_agent(row["ws_key"], row["agent_key"]), await store.get_ns(row["ws_key"])
        if cur is None or cur["id"] != row["id"] or cur["state"] != "running":
            return False
        fp = deploy_fp(cur["conf_fp"], ns["key_fp"]) if ns and ns.get("key_fp") else cur["deployed_fp"]
        if cur["deployed_fp"] == fp:
            return False
        # first mark, then look: a run that takes the Agent from now on waits for the deploy
        marked = await deploy.mark(cur, fp)
        if marked is None:
            return False
        if await in_flight(marked["agent_id"]) > 1:  # another run took it before the mark: it keeps its Agent
            await store.update_agent(marked["id"], state="running", deployed_fp=cur["deployed_fp"])
            return False
        deploy.start(marked, ns["namespace_id"], fp)
    return True


async def _place(row: dict, ns_id: str, fp: str, evict: bool = True) -> str | None:
    """Start deploying an Agent when a slot is free, or (`evict`) after stopping the running one unused longest
    → "running" (already), "deploying" (now, by us or another process) or None (no slot, or the row is gone).
    The deploy is marked with the fingerprint of the row as it is under the lock (`fp` is what the caller saw
    before it waited for the lock; a sync may have changed the values or the key since)."""
    async with lock(SLOTS_LOCK, LOCK_WAIT_S, LOCK_TTL_S):
        rows = await store.list_agents()
        cur = next((r for r in rows if r["id"] == row["id"]), None)
        if cur is None or cur["state"] == "running":
            return cur and "running"
        if deploy.deploying(cur):
            return "deploying"
        others = [r for r in rows if r["id"] != cur["id"] and deploy.live(r)]
        if len(others) >= settings().oce_max_running_agents:
            if not evict:
                return None
            for victim in sorted((r for r in others if r["state"] == "running"), key=deploy.used):
                if await _stop(victim):
                    break
            else:
                return None
        ns = await store.get_ns(cur["ws_key"])
        if ns is not None and ns.get("key_fp"):
            fp = deploy_fp(cur["conf_fp"], ns["key_fp"])
        cur = await deploy.mark(cur, fp)
        if cur is None:
            return None
        deploy.start(cur, ns_id, fp)  # right after the mark: nobody sees `deploying` without its task
    return "deploying"


# ---- acquire ----
async def _announce(
    on_deploy: Callable | None, told: set[str], model: str, effort: str | None, why: str
) -> None:
    """Tell the run why it waits: "starting" (its Agent deploys) or "waiting" (for a free slot), each once."""
    if on_deploy is None or why in told:
        return
    told.add(why)
    try:
        res = on_deploy(model, effort, why)
        if inspect.isawaitable(res):
            await res
    except Exception as e:  # noqa: BLE001  (an event, not the run)
        log.warning("on_deploy: %s", type(e).__name__)


def _current(
    row: dict | None, ns: dict | None, conf: dict, agent: dict, model: str, effort: str | None
) -> bool:
    """OCE has this agent with today's key, name, description, model and effort."""
    if not row or not row.get("agent_id") or not ns or not ns.get("key_fp"):
        return False
    base = conf.get("base_url")
    values = agent_values(name=agent.get("name") or agent["key"], description=agent.get("description") or "",
                          model=model, effort=effort, base_url=base)  # fmt: skip
    return ns["key_fp"] == key_fp(conf.get("api_key") or "", base) and row["conf_fp"] == conf_fp(values)


async def _row(ws_key: str, conf: dict, agent: dict, model: str, effort: str | None) -> tuple[dict, dict]:
    """The agent's row and the workspace's Namespace row; a sync first when OCE does not have today's values."""
    row, ns = await store.get_agent(ws_key, agent["key"]), await store.get_ns(ws_key)
    if not _current(row, ns, conf, agent, model, effort):
        res = await occ_sync.sync_workspace(ws_key, conf, wait_s=SYNC_WAIT_S)
        why = res.get("error") or (res.get("errors") or {}).get(agent["key"])  # the whole sync, or this agent
        if why:
            raise models.ModelUnavailable(why)
        row, ns = await store.get_agent(ws_key, agent["key"]), await store.get_ns(ws_key)
    if not row or not row.get("agent_id") or not ns or not ns.get("key_fp"):
        raise models.ModelUnavailable(NOT_YET)
    return row, ns


async def acquire(ws_key: str, conf: dict, agent: dict, lease: str,
                  on_deploy: Callable | None = None) -> tuple[str, str, str | None, str | None]:  # fmt: skip
    """The Agent a run of `agent` (its registry row as a dict) uses → (agent_id, model, effort, revision_id).

    Model and effort are the agent's own (`models.pick`: a model that is no longer enabled falls back to the
    workspace default). An agent OCE does not have yet, or has on old values, is synced first. The Agent is
    deployed when it is not running. `lease` is held on it until `release`. on_deploy(model, effort, reason) is
    called when the run has to wait: reason "starting" (its Agent deploys) or "waiting" (for a free slot), each at
    most once. A running Agent on old values or an old key is deployed again first, so the model and effort
    in the answer are the ones the run gets, except when another run is in flight on that Agent (then it is used
    as it is, and redeployed in the background later). Raises models.ModelUnavailable (work-svc: 503) with a
    readable reason.
    """
    try:
        model, effort = models.pick(conf, agent.get("model"), agent.get("effort"))
        row, ns = await _row(ws_key, conf, agent, model, effort)
        return await _use(agent, row, model, effort, lease, on_deploy)
    except Busy:
        raise models.ModelUnavailable(LOCK_BUSY) from None
    except occ.OccError as e:
        raise models.ModelUnavailable(str(e)) from None


async def _use(agent: dict, row: dict, model: str, effort: str | None, lease: str,
               on_deploy: Callable | None) -> tuple[str, str, str | None, str | None]:  # fmt: skip
    name, told = agent.get("name") or agent["key"], set()
    deadline, held = time.monotonic() + settings().oce_deploy_wait_s, row["agent_id"]
    ticket = occ_slots.Ticket(time.time(), row["ws_key"], row["agent_key"], lease)
    served = False  # it waited for a deploy: that Agent is for this run, whoever waits next
    await hold(held, lease)
    try:
        while True:
            # read after the hold: a stop sees the run
            row = await store.get_agent(row["ws_key"], row["agent_key"])
            if row is None or not row["agent_id"]:
                raise models.ModelUnavailable(REMOVED)
            if row["agent_id"] != held:  # a sync made the Agent again: the lease moves with it
                await hold(row["agent_id"], lease)
                await unhold(held, lease)
                held = row["agent_id"]
                continue
            # read every turn: a sync may change the values or the key while the run waits for a slot
            ns = await store.get_ns(row["ws_key"])
            if ns is None or not ns.get("key_fp"):
                raise models.ModelUnavailable(NOT_YET)
            ns_id, fp = ns["namespace_id"], deploy_fp(row["conf_fp"], ns["key_fp"])
            left = deadline - time.monotonic()
            known = row["state"] == "failed" and row["deployed_fp"] == fp  # it failed on these values and key
            if (
                known and (row["error"] or {}).get("code") == "NOT_CONNECTED"
            ):  # OCE was away: that says nothing of it
                known = False
            if row["state"] == "running" and not served and await occ_slots.closed(row):
                if left <= 0:
                    raise models.ModelUnavailable(SLOTS_BUSY)
                await occ_slots.queue(ticket)
                await unhold(held, lease)  # off the Agent: it has to get empty
                await _announce(on_deploy, told, model, effort, "waiting")
                await asyncio.sleep(min(SLOT_POLL_S, left))
                await hold(held, lease)
                continue
            if row["state"] == "running":
                # on today's values and key, or another run is on it (never redeployed under a run)
                if row["deployed_fp"] == fp or await in_flight(held) > 1:
                    await occ_slots.leave(ticket)  # here: a cancel in it still ends the lease
                    return held, model, effort, row["deployed_revision_id"]
                if left <= 0:
                    raise models.ModelUnavailable(STARTING)
                if not await _renew(row):
                    continue
                placed = "deploying"
            else:
                if known and deploy.age(row["deploy_requested_at"]) < RETRY_FAILED_S:
                    raise models.TooSoon(reason(row["error"], name, model))
                if left <= 0:
                    raise models.ModelUnavailable(STARTING if deploy.deploying(row) else SLOTS_BUSY)
                first = not await occ_slots.behind(ticket)
                placed = await _place(row, ns_id, fp, evict=not known) if first else None
            if placed == "deploying":
                served = True
                await _announce(on_deploy, told, model, effort, "starting")
                # the row as it is now: another process may have marked it after this turn read it
                row = await store.get_agent(row["ws_key"], row["agent_key"])
                if row is None or not deploy.deploying(row):
                    continue
                if not await deploy.wait(row, ns_id, deadline - time.monotonic()):
                    raise models.ModelUnavailable(STARTING)
                done = await store.get_agent(row["ws_key"], row["agent_key"])
                if done is not None and done["state"] == "failed":
                    raise models.ModelUnavailable(reason(done["error"], name, model))
                if done is not None and deploy.deploying(done):  # the follow ended with no end: no busy loop
                    await asyncio.sleep(max(0.0, min(SLOT_POLL_S, deadline - time.monotonic())))
            elif placed is None:
                if known:  # no free slot, and no other Agent is stopped for a deploy that failed before
                    raise models.TooSoon(reason(row["error"], name, model))
                await occ_slots.queue(ticket)
                await _announce(on_deploy, told, model, effort, "waiting")
                await asyncio.sleep(min(SLOT_POLL_S, left))
    except BaseException:
        try:
            await unhold(held, lease)
        finally:
            await occ_slots.leave(ticket)
        raise


# ---- background redeploys ----
def schedule(ws_key: str, keys: Iterable[str] = (), wait_for: Iterable[str] = ()) -> None:
    """Background work for a workspace, debounced DEBOUNCE_S: redeploy the running Agents of these agent keys, and
    sync the workspace again once the runs in flight on the `wait_for` Agent ids ended (a removal that waited).
    """
    _queue.setdefault(ws_key, set()).update(keys)
    _waits.setdefault(ws_key, set()).update(a for a in wait_for if a)
    t = _drains.get(ws_key)
    if t is None or t.done():
        _drains[ws_key] = asyncio.create_task(_drain(ws_key))


async def _drain(ws_key: str) -> None:
    try:
        while _queue.get(ws_key) or _waits.get(ws_key):
            await asyncio.sleep(DEBOUNCE_S)
            for key in sorted(_queue.pop(ws_key, set())):
                try:
                    await _redeploy(ws_key, key)
                except asyncio.CancelledError:
                    raise
                except Exception as e:  # noqa: BLE001  (the next sync plans it again)
                    log.warning("redeploy %s %s: %s", ws_key, key, e)
            waits = _waits.get(ws_key)
            if waits and not any([await in_flight(a) for a in waits]):  # removals that waited for runs
                _waits.pop(ws_key, None)
                try:
                    await occ_sync.sync_workspace(ws_key, wait_s=SYNC_WAIT_S)
                except Exception as e:  # noqa: BLE001  (the reconcile loop retries)
                    log.warning("sync %s after runs ended: %s", ws_key, type(e).__name__)
            elif waits:
                await asyncio.sleep(WAIT_POLL_S)
    finally:
        if _drains.get(ws_key) is asyncio.current_task():
            _drains.pop(ws_key, None)


async def _redeploy(ws_key: str, key: str) -> None:
    """A queued redeploy: a running Agent on old values or an old key, after its runs in flight (at most
    BUSY_WAIT_S). An Agent that is not running is left alone: it is deployed when a run needs it. Every look is
    under the slots lock and reads the row again, so two processes never deploy the same change twice, and an
    Agent that was stopped or deployed meanwhile is left alone."""
    deadline = time.monotonic() + BUSY_WAIT_S
    while True:
        async with lock(SLOTS_LOCK, LOCK_WAIT_S, LOCK_TTL_S):
            row, ns = await store.get_agent(ws_key, key), await store.get_ns(ws_key)
            if not row or not row["agent_id"] or not ns or not ns.get("key_fp"):
                return
            fp = deploy_fp(row["conf_fp"], ns["key_fp"])
            if row["state"] != "running" or row["deployed_fp"] == fp:
                return
            # first mark, then look: a run that takes it now waits for the deploy
            cur = await deploy.mark(row, fp)
            if cur is None:
                return
            if not await in_flight(cur["agent_id"]) or time.monotonic() > deadline:
                task = deploy.start(cur, ns["namespace_id"], fp)
                break
            await store.update_agent(cur["id"], state="running", deployed_fp=row["deployed_fp"])
        await asyncio.sleep(WAIT_POLL_S)
    await task  # one deploy at a time per workspace queue


async def shutdown() -> None:
    """Lifespan stop: end this process's background work and the leases of its runs. A deploy that is under way
    goes on in OCC; its row stays `deploying` and the next process follows it (utils/occ_deploy.resume)."""
    tasks = [*_drains.values(), *_deploys.values()]
    for t in tasks:
        t.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    _drains.clear()
    _deploys.clear()
    await drop_leases()


# ---- status and idle stop ----
async def _listing(ns: dict | None) -> dict[str, dict] | None:
    """The Namespace's Agents as OCC reports them now, by id (None: not readable now, show what was saved)."""
    if not ns:
        return None
    try:
        agents = await occ.client().get(f"/namespaces/{ns['namespace_id']}/agents") or []
    except occ.OccError:
        return None
    return {a["id"]: a for a in agents if isinstance(a, dict) and a.get("id")}


async def _absent(ws_key: str, agent: dict) -> tuple[str | None, str | None, str]:
    """Model, effort and the reason for an agent that is not in OCE now."""
    conf = await models.workspace_conf(ws_key)
    model, effort = agent.get("model"), agent.get("effort")
    if conf.get("unknown"):
        return model, effort, models.UNAVAILABLE
    if not conf.get("api_key"):
        return model, effort, "Set up OpenAI first"
    try:
        model, effort = models.pick(conf, model, effort)
    except models.ModelError:
        return model, effort, "Enable a model first"
    return model, effort, ABSENT


def _shown(error: dict | None) -> dict | None:
    """A failed deploy's error as OCC gave it (without our own `pod` mark, see occ_deploy.stuck)."""
    return {k: v for k, v in error.items() if k != "pod"} if isinstance(error, dict) else error


async def status(ws_key: str) -> list[dict]:
    """One item per active agent of this workspace (never another's): where it is in OCE → state `absent` (not
    in OCE now, `reason` says why), `stopped`, `deploying`, `running` or `failed` (`reason` says why), with its
    model, effort, revision, last error and runs in flight. Read live from OCC with one call; while OCC does not
    answer, as last saved."""
    agents, ns = await store.registry_agents(ws_key), await store.get_ns(ws_key)
    rows = {r["agent_key"]: r for r in await store.list_agents(ws_key)}
    listing = await _listing(ns) if rows else None
    out = []
    for a in agents:
        r = rows.get(a["key"])
        item = {"key": a["key"], "name": a["name"], "model": a.get("model"), "effort": a.get("effort"),
                "agent_id": None, "namespace_id": ns["namespace_id"] if ns else None, "state": "absent",
                "reason": None, "revision": None, "error": None, "in_flight": 0, "last_used_at": None}  # fmt: skip
        seen = listing.get(r["agent_id"]) if r and r["agent_id"] and listing is not None else {}
        if not r or not r["agent_id"] or seen is None:  # no row, no Agent yet, or deleted in OCE meanwhile
            item["model"], item["effort"], item["reason"] = await _absent(ws_key, a)
            out.append(item)
            continue
        state, rev = "stopped" if r["state"] == "deploying" and not deploy.deploying(r) else r["state"], None
        if r["state"] in ("running", "failed"):
            rev = r["deployed_revision_id"]
        if seen and state in ("running", "stopped"):
            running = seen.get("desiredRuntimeState") == "running" and bool(seen.get("activeRevisionId"))
            state, rev = ("running", seen["activeRevisionId"]) if running else ("stopped", None)
        try:
            busy = await in_flight(r["agent_id"])
        except Exception:  # noqa: BLE001  (Redis down: unknown)
            busy = None
        item |= {"model": r["model"], "effort": r["effort"] or None, "agent_id": r["agent_id"], "state": state,
                 "reason": reason(r["error"], a["name"], r["model"]) if state == "failed" else None,
                 "revision": rev, "error": _shown(r["error"]) if state == "failed" else None, "in_flight": busy,
                 "last_used_at": r["last_used_at"].isoformat() if r["last_used_at"] else None}  # fmt: skip
        out.append(item)
    return out


async def slots() -> dict:
    """{max, running}: Agent slots over every workspace (running or deploying Agents, and failed ones whose
    stop did not reach OCC yet)."""
    return {
        "max": settings().oce_max_running_agents,
        "running": sum(deploy.live(r) for r in await store.list_agents()),
    }


async def stop_idle() -> list[dict]:
    """Stop running Agents not needed for OCE_AGENT_IDLE_S (no run and no deploy since then), never one with a
    run in flight. Every agent the same: none is kept warm. Returns the rows it stopped. Also tries again the
    stop of every failed deploy whose stop did not reach OCC (it holds a slot until then)."""
    limit = settings().oce_agent_idle_s

    def idle(r: dict) -> bool:
        return r["state"] == "running" and deploy.age(deploy.used(r)) >= limit

    stopped = []
    for r in [r for r in await store.list_agents() if idle(r) or deploy.stuck(r)]:
        async with lock(SLOTS_LOCK, LOCK_WAIT_S, LOCK_TTL_S):
            cur = await store.get_agent(r["ws_key"], r["agent_key"])
            if cur is None or cur["id"] != r["id"]:
                continue
            ns = await store.get_ns(cur["ws_key"]) if deploy.stuck(cur) else None
            if ns is not None:
                await deploy.halt_again(cur, ns["namespace_id"])
            elif idle(cur) and await _stop(cur):
                stopped.append(cur)
    return stopped


async def idle_loop() -> None:
    """Every IDLE_EVERY_S: stop idle Agents (oce-svc lifespan, agentic only)."""
    while True:
        await asyncio.sleep(IDLE_EVERY_S)
        if non_agentic():
            continue
        try:
            await stop_idle()
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001  (the loop never dies)
            log.warning("idle stop: %s", type(e).__name__)
