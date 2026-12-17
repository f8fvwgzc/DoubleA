"""The single OCC steps of the OCE sync (R90, docs/oce.md): a workspace's Namespace and Credential Source, and
making, changing and removing one Agent with its Configuration. utils/occ_sync.py decides what to do; the steps
here do it and keep oce.occ_namespaces / oce.occ_agents (utils/occ_store.py) in line.

Each step can run again after a crash: what a POST finds already there (409) is adopted, and what a DELETE finds
gone (404) counts as done.
"""

import asyncio
import logging
import time

from . import occ
from . import occ_deploy as deploy
from . import occ_store as store
from .occ_locks import in_flight
from .occ_resources import namespace_name, ws_of_namespace

log = logging.getLogger("oce.occ_ops")
SOURCE = "openai"  # the Credential Source name in each Namespace
GONE_S = 60.0  # an Agent being deleted and its Configuration still referenced (409): wait this long
POLL_S = 0.5
NS_READY_S = 60.0
NS_NAMES = 9  # dw-<ws>, dw-<ws>-2 … dw-<ws>-9: names tried when OCC keeps deleted ones reserved


class Removing(occ.OccError):
    """OCC is still deleting the Agent that had this name (longer than GONE_S), so no new one can be made yet.
    str() is the message alone: a person reads it."""

    def __init__(self, name: str):
        super().__init__(409, "RESOURCE_CONFLICT", f"the old Agent '{name}' is still being removed from "
                         "OpenClaw Enterprise: try again in a minute")  # fmt: skip

    def __str__(self) -> str:
        return self.message


def _suffix(ns: dict) -> int:
    tail = (ns.get("name") or "")[36:]
    return int(tail) if tail.isdigit() else 1


async def namespace(c: occ.Occ, ws_key: str) -> str:
    """The workspace's ready Namespace: ours, else the live one with the workspace's name (adopted), else a new
    one."""
    row = await store.get_ns(ws_key)
    if row:
        try:
            return await ready(c, await c.get(f"/namespaces/{row['namespace_id']}"))
        except occ.OccError as e:
            if e.status != 404:
                raise
        for r in await store.list_agents(ws_key):  # deleted, or OCC was rebuilt: nothing we knew in it exists
            await deploy.cancel(r["agent_id"])
            await store.delete_agent(r["id"])
    ns = await _new_namespace(c, ws_key)
    await store.save_ns(ws_key, namespace_id=ns["id"], credential_source_id=None, key_fp=None)
    return await ready(c, ns)


async def _new_namespace(c: occ.Occ, ws_key: str) -> dict:
    """POST `dw-<ws hex>`. The name is taken (409): adopt the workspace's live Namespace when OCC lists one (made
    just before a crash). OCC lists none: the name belongs to a deleted Namespace, and OCC keeps such names
    reserved for good, so the next free `dw-<ws hex>-<n>` is made."""
    base, last = namespace_name(ws_key), None
    for n in range(1, NS_NAMES + 1):
        try:
            return await c.post("/namespaces", {"name": base if n == 1 else f"{base}-{n}"})
        except occ.OccError as e:
            if e.status != 409:
                raise
            last = e
        if n == 1:
            mine = [x for x in await c.get("/namespaces") or []
                    if ws_of_namespace(x.get("name") or "") == ws_key
                    and x.get("status") in ("provisioning", "ready")]  # fmt: skip
            if mine:
                return max(mine, key=_suffix)
    raise last


async def ready(c: occ.Occ, ns: dict) -> str:
    deadline = time.monotonic() + NS_READY_S
    while ns.get("status") == "provisioning" and time.monotonic() < deadline:
        await asyncio.sleep(POLL_S)
        ns = await c.get(f"/namespaces/{ns['id']}")
    if ns.get("status") != "ready":
        raise occ.OccError(
            409, "NAMESPACE_NOT_READY", f"the OCE Namespace {ns.get('name')} is {ns.get('status')}"
        )
    return ns["id"]


async def source(c: occ.Occ, ws_key: str, ns_id: str, key: str, kfp: str) -> tuple[str, bool]:
    """The Credential Source with this key → (id, changed). A new key is PATCHed into the same Source."""
    row = await store.get_ns(ws_key) or {}
    cs_id = row.get("credential_source_id")
    if cs_id and row.get("key_fp") == kfp:
        return cs_id, False
    path = f"/namespaces/{ns_id}/credential-sources"
    if cs_id:
        try:
            await c.patch(f"{path}/{cs_id}", {"secret": key})
        except occ.OccError as e:
            if e.status != 404:
                raise
            cs_id = None
    if not cs_id:
        try:
            cs_id = (await c.post(path, {"name": SOURCE, "type": "static", "secret": key}))["id"]
        except occ.OccError as e:  # made just before a crash: adopt it
            found = e.status == 409 and next(
                (s for s in await c.get(path) or [] if s.get("name") == SOURCE), None
            )
            if not found:
                raise
            cs_id = found["id"]
            await c.patch(f"{path}/{cs_id}", {"secret": key})
    await store.save_ns(ws_key, credential_source_id=cs_id, key_fp=kfp)
    return cs_id, True


async def agents(c: occ.Occ, ns_id: str) -> dict[str, dict]:
    """The Namespace's Agents by name."""
    return {a["name"]: a for a in await c.get(f"/namespaces/{ns_id}/agents") or [] if a.get("name")}


def bound(agent: dict, cs_id: str) -> bool:
    """The Agent authenticates with this Source (unknown when OCC could not read its settings)."""
    auth = agent.get("harnessAuth")
    return "harnessAuth" not in agent or isinstance(auth, dict) and auth.get("sourceId") == cs_id


async def set_values(c: occ.Occ, ns_id: str, cfg_id: str, values: dict) -> str | None:
    """PATCH the values at the generation just read (409: read it again, once). None: the Configuration is gone."""
    path = f"/namespaces/{ns_id}/configurations/{cfg_id}"
    for attempt in range(2):
        try:
            gen = (await c.get(path))["generation"]
            await c.patch(path, {"values": values, "expectedGeneration": gen})
            return cfg_id
        except occ.OccError as e:
            if e.status == 404:
                return None
            if e.status != 409 or attempt:
                raise
    return cfg_id


async def create(c: occ.Occ, ns_id: str, body: dict) -> dict:
    """POST the Agent; its name taken (409) → wait out an Agent being deleted (`Removing` when that takes longer
    than GONE_S), or adopt one made before a crash."""
    path = f"/namespaces/{ns_id}/agents"
    try:
        return await c.post(path, body)
    except occ.OccError as e:
        found = e.status == 409 and next(
            (a for a in await c.get(path) or [] if a.get("name") == body["name"]), None
        )
        if not found:
            raise
    if found.get("status") == "deleting":
        if not await gone(c, ns_id, found["id"], time.monotonic() + GONE_S):
            raise Removing(body["name"])
        return await c.post(path, body)
    keep = ("configurationId", "harnessAuth", "credentialSources")
    return await c.patch(f"{path}/{found['id']}", {f: body[f] for f in keep})


async def quiet(call) -> None:
    """A stop or delete: already gone (404) or in another state (409) is fine."""
    try:
        await call
    except occ.OccError as e:
        if e.status not in (404, 409):
            raise


async def gone(c: occ.Occ, ns_id: str, agent_id: str, deadline: float) -> bool:
    """Wait until the Agent's (asynchronous) deletion finished."""
    while True:
        try:
            await c.get(f"/namespaces/{ns_id}/agents/{agent_id}")
        except occ.OccError as e:
            if e.status == 404:
                return True
            raise
        if time.monotonic() >= deadline:
            return False
        await asyncio.sleep(POLL_S)


async def remove(c: occ.Occ, ns_id: str, row: dict) -> bool:
    """Stop and delete an Agent, then its Configuration, then the row. False: a run is in flight on it (left for
    the background queue). A deploy this process follows for it is called off first. A Configuration still
    referenced after GONE_S stays in the row for the next sync."""
    aid, deadline = row.get("agent_id"), time.monotonic() + GONE_S
    if aid and await in_flight(aid):
        return False
    if aid:
        await deploy.cancel(aid)
        await quiet(c.post(f"/namespaces/{ns_id}/agents/{aid}/stop"))
        await quiet(c.delete(f"/namespaces/{ns_id}/agents/{aid}"))
        await gone(c, ns_id, aid, deadline)
    cfg = row.get("configuration_id")
    while cfg:
        try:
            await c.delete(f"/namespaces/{ns_id}/configurations/{cfg}")
            break
        except occ.OccError as e:
            if e.status == 404:
                break
            if e.status != 409:
                raise
        if time.monotonic() >= deadline:
            if row.get("id"):
                await store.update_agent(row["id"], agent_id=None, state="stopped", deployed_fp=None,
                                         deployed_revision_id=None)  # fmt: skip
            return True
        await asyncio.sleep(POLL_S)
    if row.get("id"):
        await store.delete_agent(row["id"])
    return True
