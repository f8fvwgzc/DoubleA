"""DoubleA agents → OpenClaw Enterprise (R90, docs/oce.md).

Per workspace (`ws_key`: its uuid) oce-svc keeps in OCC:
- a Namespace `dw-<ws hex>` (kept for good: OCC keeps deleted names reserved),
- a static Credential Source `openai` holding the workspace's OpenAI key, or the `.env` fallback key when it has
  none of its own (OCC's PostgreSQL, the runtime's env; never in our tables),
- per active agent of the registry (oce.agents) a Configuration (utils/occ_resources.agent_values) and an embedded
  Agent named by the agent key that authenticates with that Source. What exists is in oce.occ_namespaces /
  oce.occ_agents (utils/occ_store.py).

`sync_workspace` makes OCC match: new key → PATCH the Source (running Agents turn stale); a new agent, or a changed
name, description, model, effort or base URL → Configuration + Agent; a disabled agent, an Agent that is not one
of ours (also the old `dw-<model>-<effort>` ones) → stop, delete the Agent, then its Configuration. No key or no
enabled model → `drop`: Agents, Configurations and the Source go, the Namespace stays. A workspace with a key and
no agent keeps its Namespace and Source. Writes run under the Redis lock `oce:occ:lock:<ws>` (renewed while the
sync works); the settings generation and the lock are checked before each write batch. Nothing is deployed here:
an Agent is deployed when a run needs it (utils/occ_agents.acquire); only running Agents on old values or an old
key are redeployed in the background.

`reconcile` (every OCE_RECONCILE_S) makes the registry follow work-svc (`align`), removes what the old shared
`dw-env` Namespace held, and syncs every workspace that has a Namespace row or an active agent.
"""

import asyncio
import logging
import time
import uuid
from contextvars import ContextVar

from doublea_common import non_agentic

from ..config import settings
from . import clients, models, occ, occ_agents
from . import occ_deploy as deploy
from . import occ_ops as ops
from . import occ_store as store
from .occ_locks import Busy, Held, lock
from .occ_resources import DEFAULT_BASE_URL, agent_name, agent_values, conf_fp, deploy_fp, key_fp
from .redis import k, redis

log = logging.getLogger("oce.occ_sync")
LOCK_S = 120
WAIT_S = 10.0  # a sync waits this long for another sync of the same workspace, then leaves it a note
BACKOFF_S = 5.0
GRACE_S = 120  # a registry row this young is not judged by `align`: work-svc may not have committed yet
ENV_ROW = "env"  # the oce.occ_namespaces row of R88's shared `dw-env` Namespace (removed by the reconcile)
_held: ContextVar[Held | None] = ContextVar("occ_sync_lock", default=None)


GONE_S = 24 * 3600
LEAVE_WAITS_S = (0, 1, 3, 6)


class Stale(Exception):
    """The settings changed during the sync: read them again."""


def _out(ns_id: str | None = None, changed: bool = False, rows=(), deploying=(), **extra) -> dict:
    """The sync answer. `errors` {agent key: why}: agents OCC refused while the others were synced (they are not
    in `agents`). The top-level `error` (in `extra`) still means that the whole sync failed."""
    return {"namespace": ns_id, "changed": changed,
            "agents": [{"key": r["agent_key"], "model": r["model"], "effort": r["effort"] or None,
                        "agent_id": r["agent_id"], "state": r["state"]} for r in rows],
            "deploying": list(deploying), "errors": {}, **extra}  # fmt: skip


async def _check(ws_key: str, conf: dict) -> None:
    """Before an OCC write batch: this sync still holds the workspace's lock, and the settings it read are still
    the current ones."""
    held = _held.get()
    if held is not None and held.lost:
        raise Busy(held.key)
    if conf.get("_gen") is not None and await models.generation(ws_key) != conf["_gen"]:
        raise Stale()


async def sync_workspace(ws_key: str, conf: dict | None = None, *, wait_s: float = WAIT_S) -> dict:
    """Make OCC match the workspace's active agents and OpenAI settings (`conf`, else read now) → {namespace,
    changed, agents, deploying, errors}. Never deploys an Agent that is not running and never waits for a deploy.
    Never raises for OCC or work-svc being down: the answer then has `error` (and `down`). One agent that OCC
    refuses does not stop the others: it is left out of `agents` and `errors` says why, by agent key. Another
    sync of the workspace still running after `wait_s` → `busy`, and that one runs again.
    """
    dirty = k("occ", "dirty", ws_key)
    try:
        async with lock(k("occ", "lock", ws_key), wait_s, LOCK_S) as held:
            token = _held.set(held)
            try:
                for _ in range(3):
                    conf = conf or await models.workspace_conf(ws_key)
                    if conf.get("unknown"):
                        return _out(error=models.UNAVAILABLE, down=True)
                    try:
                        out = await _apply(ws_key, conf)
                        await _check(ws_key, conf)
                    except Stale:
                        conf = None
                        continue
                    if not await redis().delete(dirty):
                        return out
                    conf = None  # a sync that found us busy asked for one more pass
                return _out(error="the OpenAI settings kept changing: try again")
            finally:
                _held.reset(token)
    except Busy:
        await redis().set(dirty, "1", ex=LOCK_S)
        ns = await store.get_ns(ws_key)
        return _out(ns["namespace_id"] if ns else None, busy=True)
    except occ.NotConnected as e:
        return _out(error=str(e), down=True)
    except occ.OccError as e:
        log.warning("sync %s: %s", ws_key, e)
        return _out(error=str(e))


async def drop(ws_key: str) -> dict:
    """Remove the workspace's Agents, Configurations and Source from OCC; keep its Namespace."""
    try:
        async with lock(k("occ", "lock", ws_key), WAIT_S, LOCK_S):
            return (await _clear(ws_key))[0]
    except Busy:
        return _out(busy=True)
    except occ.NotConnected as e:
        return _out(error=str(e), down=True)
    except occ.OccError as e:
        return _out(error=str(e))


def _gone(ws_key: str) -> str:
    return k("occ", "gone", ws_key)


async def leave(ws_key: str) -> dict:
    """`drop` for a workspace that is deleted for good: a sync that is under way, or waits, makes nothing for it any more.
    An `error` when its model key could not be taken out."""
    await redis().set(_gone(ws_key), "1", ex=GONE_S)
    await models.forget(ws_key)  # the sync under way reads the settings again, and then sees it
    for wait_s in LEAVE_WAITS_S:
        await asyncio.sleep(wait_s)
        out, ns = await drop(ws_key), await store.get_ns(ws_key)
        if out.get("error") or out.get("busy") or not (ns and ns["credential_source_id"]):
            return out
    return _out(error="its agents still use the OpenAI key: try again in a minute")


async def _wanted(ws_key: str, conf: dict) -> list[dict]:
    """What OCE should hold: the workspace's active agents, each with the model and effort it runs on (its own
    when still enabled, else the workspace default)."""
    specs = []
    for a in await store.registry_agents(ws_key):
        model, effort = models.pick(conf, a["model"], a["effort"])
        specs.append({**a, "model": model, "effort": effort})
    return specs


async def _apply(ws_key: str, conf: dict) -> dict:
    key = conf.get("api_key")  # the workspace's own key, or the .env fallback: both go into its own Source
    await _check(ws_key, conf)
    over = await redis().exists(_gone(ws_key))
    if over or not key or not any(m.get("id") for m in conf.get("models") or []):
        return (await _clear(ws_key))[0]  # the key must leave OCC, and a Source in use cannot be deleted
    specs = await _wanted(ws_key, conf)
    base_url = (conf.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
    kfp, c = key_fp(key, base_url), occ.client()
    ns_id = await ops.namespace(c, ws_key)
    await _check(ws_key, conf)
    cs_id, changed = await ops.source(c, ws_key, ns_id, key, kfp)
    listing = await ops.agents(c, ns_id)
    rows = {r["agent_key"]: r for r in await store.list_agents(ws_key)}
    wanted = {s["key"] for s in specs}
    names = {agent_name(key) for key in wanted}
    known = {r["agent_id"] for r in rows.values()}
    gone = [r for key, r in rows.items() if key not in wanted]  # disabled agents
    gone += [{"agent_id": a["id"], "configuration_id": a.get("configurationId")} for a in listing.values()
             if a["name"] not in names and a["id"] not in known]  # not ours: old variants, made by hand  # fmt: skip
    deferred = []
    for row in gone:  # removals first: their Agent names may come back below
        await _check(ws_key, conf)
        if await ops.remove(c, ns_id, row):
            changed = True
            listing = {n: a for n, a in listing.items() if a["id"] != row["agent_id"]}
        else:
            deferred.append(row["agent_id"])
    done, errors = [], {}
    for spec in specs:
        await _check(ws_key, conf)
        if (listing.get(agent_name(spec["key"])) or {}).get("id") in deferred:
            continue  # the name is still a removed Agent's (runs in flight): the sync after them makes it
        try:
            row, ch = await _agent(c, ws_key, ns_id, cs_id, spec, base_url, rows.get(spec["key"]), listing)
        except occ.NotConnected:
            raise  # OCC is down: the rest would fail the same way
        except occ.OccError as e:  # OCC refused this agent: the others are still synced
            log.warning("sync %s: agent %s: %s", ws_key, spec["key"], e)
            errors[spec["key"]] = str(e)
            continue
        done.append(row)
        changed |= ch
    plan = _plan(done, kfp)
    if plan or deferred:
        occ_agents.schedule(ws_key, plan, deferred)
    return _out(ns_id, changed, done, plan, errors=errors)


def _plan(rows: list[dict], kfp: str) -> list[str]:
    """Background redeploys: the keys of running Agents on old values or an old key. An Agent that is stopped or
    failed is not deployed here: it is deployed when a run needs it."""
    return [r["agent_key"] for r in rows
            if r["state"] == "running" and r["deployed_fp"] != deploy_fp(r["conf_fp"], kfp)]  # fmt: skip


async def _agent(c: occ.Occ, ws_key: str, ns_id: str, cs_id: str, spec: dict, base_url: str,
                 row: dict | None, listing: dict[str, dict]) -> tuple[dict, bool]:  # fmt: skip
    """One active agent (`spec`: key, name, description, model, effort): its Configuration on today's values, its
    Agent named by the key and bound to the Source, and its state as OCC reports it → (row, changed). A new
    Agent stays stopped."""
    key, model, effort = spec["key"], spec["model"], spec["effort"] or ""
    values = agent_values(name=spec["name"] or key, description=spec["description"] or "", model=model,
                          effort=spec["effort"], base_url=base_url)  # fmt: skip
    fp, changed = conf_fp(values), False
    listed = listing.get(agent_name(key))
    if listed is not None and listed.get("status") == "deleting":
        if not await ops.gone(c, ns_id, listed["id"], time.monotonic() + ops.GONE_S):
            raise ops.Removing(key)  # OCC keeps the name until the old Agent is gone: the next sync makes it
        listed = None
    if row and row["agent_id"] and (listed is None or listed["id"] != row["agent_id"]):
        # our Agent was deleted outside DoubleA (Console, OCC rebuilt): a new one is made below
        await deploy.cancel(row["agent_id"])
        row = await store.save_agent(ws_key, key, agent_id=None, state="stopped",
                                     deployed_revision_id=None, deployed_fp=None)  # fmt: skip
    cfg_id = (row or {}).get("configuration_id") or (listed or {}).get("configurationId")
    if cfg_id and not (row and row["configuration_id"] == cfg_id and row["conf_fp"] == fp):
        cfg_id = await ops.set_values(c, ns_id, cfg_id, values)
        changed = True
    if not cfg_id:
        made = await c.post(f"/namespaces/{ns_id}/configurations", {"kind": "agent", "values": values})
        cfg_id, changed = made["id"], True
    if not row or (row["configuration_id"], row["conf_fp"], row["model"], row["effort"]) != (cfg_id, fp, model, effort):  # fmt: skip
        row = await store.save_agent(
            ws_key, key, configuration_id=cfg_id, conf_fp=fp, model=model, effort=effort
        )
    bind = {
        "harnessAuth": {"method": "credential_source", "sourceId": cs_id},
        "credentialSources": [{"sourceId": cs_id}],
    }
    if listed is None:
        listed, changed = await ops.create(c, ns_id, {"name": agent_name(key), "configurationId": cfg_id,
                                                      "executionMode": "embedded", **bind}), True  # fmt: skip
    elif listed.get("configurationId") != cfg_id or not ops.bound(listed, cs_id):
        listed = await c.patch(
            f"/namespaces/{ns_id}/agents/{listed['id']}", {"configurationId": cfg_id, **bind}
        )
        changed = True
    fields = _state(row, listed)
    if fields:
        row = await store.save_agent(ws_key, key, **fields)
    if deploy.deploying(row):
        deploy.follow(row, ns_id)  # a deploy nobody follows here (this process was restarted) is picked up
    elif row["state"] == "failed" and (listed.get("desiredRuntimeState") == "running" or deploy.stuck(row)):
        row = await deploy.halt_again(row, ns_id)  # its stop after the failure did not reach OCC: again
    return row, changed


def _state(row: dict, agent: dict) -> dict:
    """Fields to save so the row says what OCC says (a deploy under way keeps its own state). A failed row
    stays failed while OCC only names the revision from before that deploy: OCC keeps `running` as the wanted
    state after a failed redeploy, and reading that as running would deploy it again at every sync."""
    fields: dict = {} if row["agent_id"] == agent["id"] else {"agent_id": agent["id"]}
    if deploy.deploying(row):
        return fields
    rev = agent.get("activeRevisionId")
    if agent.get("desiredRuntimeState") == "running" and rev:
        if row["state"] == "failed" and row["deployed_revision_id"] == rev:
            return fields
        if row["state"] != "running":
            fields["state"] = "running"
        if row["deployed_revision_id"] != rev or row["state"] == "failed":  # not our deploy: values unknown
            fields |= {"deployed_revision_id": rev, "deployed_fp": None}
    elif row["state"] in ("running", "deploying"):
        fields["state"] = "stopped"
    return fields


async def _clear(ws_key: str, requeue: bool = True) -> tuple[dict, bool]:
    """Take the workspace's Agents, Configurations and Source out of OCC → (the sync answer, True when nothing
    of them is left). Agents with a run in flight stay for now (`requeue`: a sync follows once the runs ended),
    and so does the Source, which they still use."""
    ns = await store.get_ns(ws_key)
    if ns is None:
        return _out(), True
    c, ns_id = occ.client(), ns["namespace_id"]
    try:
        listing = await ops.agents(c, ns_id)
    except occ.OccError as e:
        if e.status != 404:
            raise
        for r in await store.list_agents(
            ws_key
        ):  # the Namespace is gone (OCC rebuilt): so is everything in it
            await store.delete_agent(r["id"])
        await store.save_ns(ws_key, credential_source_id=None, key_fp=None)
        return _out(ns_id, True), True
    rows = await store.list_agents(ws_key)
    known = {r["agent_id"] for r in rows}
    gone = rows + [{"agent_id": a["id"], "configuration_id": a.get("configurationId")}
                   for a in listing.values() if a["id"] not in known]  # fmt: skip
    deferred = [r["agent_id"] for r in gone if not await ops.remove(c, ns_id, r)]
    changed = bool(gone)
    cs = ns.get("credential_source_id")
    if deferred:  # runs in flight still use the key: the Source goes once they ended
        if requeue:
            occ_agents.schedule(ws_key, (), deferred)
    elif cs:
        try:
            await c.delete(f"/namespaces/{ns_id}/credential-sources/{cs}")
            cs = None
        except occ.OccError as e:
            if e.status == 404:
                cs = None
            elif e.status != 409:
                raise
        await store.save_ns(ws_key, credential_source_id=cs, key_fp=None)  # a Source in use (409): next sync
        changed = True
    return _out(ns_id, changed), not deferred and not cs


async def align(homes: list[dict], managed: frozenset[str] | set[str] = frozenset()) -> int:
    """Make the registry follow work-svc, which says whether an agent exists and is active (`agents.home`: {key,
    workspace_id, is_active}). Rows older than GRACE_S only: missing or inactive there → `disabled` here; active
    there but disabled here → `active`; a row without a workspace gets it. Only these two fields change and
    nothing is deleted. Agents of `managed` workspaces (control namespaces, R91) are not work-svc's: they are left
    alone. Returns how many rows changed."""
    home = {h["key"]: h for h in homes if isinstance(h, dict) and h.get("key")}
    changed = 0
    for r in await store.registry_rows():
        if r["age_s"] is not None and r["age_s"] < GRACE_S:  # by the database's clock, which wrote updated_at
            continue
        if r["workspace_id"] in managed:
            continue
        h = home.get(r["key"]) or {}
        active = bool(h.get("is_active"))
        status = None if (r["status"] == "active") == active else "active" if active else "disabled"
        ws = None
        if not r["workspace_id"] and h.get("workspace_id"):
            ws = str(uuid.UUID(str(h["workspace_id"])))
        if status or ws:
            await store.set_registry(r["key"], status=status, workspace_id=ws)
            log.info("registry %s follows work-svc: %s", r["key"], status or "workspace set")
            changed += 1
    return changed


async def _drop_env() -> bool:
    """R88 kept one shared Namespace `dw-env` for workspaces on the `.env` key. It is no longer used: take out
    what it holds, then forget its row (the empty Namespace stays in OCE). True: OCC is not reachable."""
    if await store.get_ns(ENV_ROW) is None:
        return False
    try:
        _, clean = await _clear(ENV_ROW, requeue=False)
    except occ.NotConnected:
        return True
    except occ.OccError as e:
        log.warning("removing the old dw-env Agents: %s", e)
        return False
    if clean:
        await store.delete_ns(ENV_ROW)
    return False


async def _homes() -> list[dict] | None:
    """Which agents exist, by work-svc (`agents.home`). None: it did not answer. Without a work-svc there are none."""
    if settings().standalone:
        return []
    try:
        homes = await clients.work().call("agents.home", {})
    except Exception as e:  # noqa: BLE001  (work-svc down or restarting)
        log.warning("reconcile: work-svc did not answer agents.home: %s", type(e).__name__)
        return None
    return homes if isinstance(homes, list) else None


async def reconcile() -> bool:
    """One pass: ask work-svc once which agents exist (`agents.home`), `align` the registry to it, clear the old
    `dw-env` Namespace, then sync every workspace that has a Namespace row or an active agent. work-svc does not
    answer → only the control namespaces (R91) are synced, they do not depend on it. True when OCC or work-svc was
    down (the loop then retries sooner). One workspace whose settings cannot be read does not stop the others.
    """
    managed = set(await store.managed_workspaces())
    homes = await _homes()
    if homes is None and not managed:
        return True
    if homes is not None:
        if not settings().standalone:  # nobody to follow: an empty answer would disable every agent
            await align(homes, managed)
        if await _drop_env():
            return True
    keys = (set(await store.all_ws_keys()) | set(await store.agent_workspaces())) - {ENV_ROW}
    if homes is None:
        keys &= managed
    unread = 0
    for wk in sorted(keys):
        res = await sync_workspace(wk, wait_s=0)
        if res.get("down") and res.get("error") != models.UNAVAILABLE:
            return True  # OCC itself is down: the rest would fail the same way
        if res.get("down"):
            log.warning("reconcile: the OpenAI settings of %s could not be read", wk)
            unread += 1
    return homes is None or (bool(keys) and unread == len(keys))


async def reconcile_loop() -> None:
    """Every OCE_RECONCILE_S: `reconcile` (oce-svc lifespan, agentic only). While OCC or work-svc is down: again
    after 5 s, doubling up to the period."""
    delay = backoff = BACKOFF_S
    while True:
        await asyncio.sleep(delay)
        period = max(settings().oce_reconcile_s, BACKOFF_S)
        down = False
        if not non_agentic():
            try:
                down = await reconcile()
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001  (Postgres or Redis down: the loop never dies)
                log.warning("reconcile: %s", type(e).__name__)
                down = True
        delay, backoff = (backoff, min(backoff * 2, period)) if down else (period, BACKOFF_S)
