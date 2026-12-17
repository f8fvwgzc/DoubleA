"""One OCE Agent's deploy, from the request to its end (R90, docs/oce.md).

OCC runs a deploy by itself; oce-svc only asks for it and then reads its status until it ends. So a deploy never
depends on the process that asked for it:
- `start` asks OCC and follows the deployment in a task of this process.
- `follow` is for a row that says `deploying` with no task here (another process asked, or the one that did was
  restarted): it finds the revision OCC made after the row was marked and follows that one to the end.
- The row ends `running`, `failed` or `stopped`. A deploy that failed is stopped at once (`halt`): OCC keeps the
  failed pod, or the revision before it, and that would hold memory which no slot counts. When that stop does
  not reach OCC the row is `stuck`: it keeps its slot until `halt_again` got the stop through.
- OCC also reports `failed` for a deployment that did not fail: a newer deploy replaced it (SUPERSEDED: that one
  is followed) or the Agent was stopped (STOPPED: the row says `stopped`). Neither is stored as a failure.
- Every write here is an update of the row by its id: a row that a sync removed meanwhile is never made again.
"""

import asyncio
import logging
import time
from datetime import UTC, datetime

from ..config import settings
from . import occ
from . import occ_store as store
from .occ_resources import deploy_fp, error_of
lazy from . import occ_agents

log = logging.getLogger("oce.occ_deploy")
POLL_S = 2.0  # deployment status poll
# A row marked deploying this long ago with no new revision in OCC: no deploy was asked for.
ADOPT_AFTER_S = 10.0
# Clocks of oce-svc and OCC may differ this much (a failed deploy is retried after 60 s at least).
SKEW_S = 30.0
SUPERSEDED = ("REVISION_SUPERSEDED", "REPOSITORY_REVISION_SUPERSEDED")  # a newer deploy replaced this one
STOPPED = ("REVISION_STOPPED", "REPOSITORY_REVISION_STOPPED")  # the Agent was stopped under the deploy
_deploys: dict[str, asyncio.Task] = {}  # agent_id → this process's follow of its deploy


def now() -> datetime:
    return datetime.now(UTC)


def age(when: datetime | None) -> float:
    return (now() - when).total_seconds() if when else float("inf")


def deploying(row: dict) -> bool:
    """Deploying, and not left over from a deploy nobody could follow to its end."""
    return row["state"] == "deploying" and age(row["deploy_requested_at"]) < settings().oce_deploy_timeout_s + 60  # fmt: skip


def stuck(row: dict) -> bool:
    """Failed, and the stop after it did not reach OCC: its pod may still run."""
    return row["state"] == "failed" and bool((row["error"] or {}).get("pod"))


def live(row: dict) -> bool:
    """Holds a slot: running, deploying, or failed with a pod that may still run."""
    return row["state"] == "running" or deploying(row) or stuck(row)


def used(row: dict) -> datetime:
    """When the Agent was last needed: the later of its last run and its last deploy (a fresh deploy is not idle)."""
    times = [t for t in (row["last_used_at"], row["deploy_requested_at"]) if t]
    return max(times) if times else datetime.min.replace(tzinfo=UTC)


async def mark(row: dict, fp: str) -> dict | None:
    """The row says `deploying` from now (None: the row is gone)."""
    return await store.update_agent(row["id"], state="deploying", deploy_requested_at=now(), deployed_fp=fp, error=None)  # fmt: skip


async def _end(row: dict, **fields) -> dict | None:
    """Write the end of the deploy this row was read with. None, and nothing written: the row is gone, or it was
    marked again meanwhile (another process deploys it now and writes its own end)."""
    seen = {"state": "deploying", "deploy_requested_at": row["deploy_requested_at"]}
    return await store.update_agent_if(row["id"], seen, **fields)


async def halt(ns_id: str, agent_id: str) -> bool:
    """Stop an Agent whose deploy failed. Already stopped or gone is fine; False: OCC did not take the stop (the
    idle loop and the next sync try again: `halt_again`)."""
    try:
        await occ.client().post(f"/namespaces/{ns_id}/agents/{agent_id}/stop")
    except occ.OccError as e:
        if e.status not in (404, 409):
            log.warning("stopping %s after a failed deploy: %s", agent_id, e.code)
            return False
    return True


async def halt_again(row: dict, ns_id: str) -> dict:
    """A failed row whose Agent OCC may still run: stop it again. When OCC took the stop, the `stuck` mark goes
    and the row no longer holds a slot. Returns the row as it is now."""
    if not await halt(ns_id, row["agent_id"]) or not stuck(row):
        return row
    seen = {"state": "failed", "deploy_requested_at": row["deploy_requested_at"]}
    error = {k: v for k, v in row["error"].items() if k != "pod"}
    return await store.update_agent_if(row["id"], seen, error=error) or row


async def _failed(row: dict, ns_id: str, error: dict | str, message: str = "") -> dict | None:
    """The deploy failed: stop the Agent, then save why and when (the retry window counts from now). A stop that
    OCC did not take is saved with the error (`pod`), so the row keeps its slot (`stuck`)."""
    error = error if isinstance(error, dict) else {"code": error, "message": message, "detail": None}
    if not await halt(ns_id, row["agent_id"]):
        error = {**error, "pod": True}
    return await store.update_agent(row["id"], state="failed", error=error, deploy_requested_at=now())


async def _deploy(row: dict, ns_id: str, fp: str, rev: str | None = None) -> dict | None:
    """Deploy an Agent marked deploying, or follow the deployment `rev` that is already under way, to its end →
    the row (running, failed or stopped), or None when the row or the Agent is gone."""
    c, path = occ.client(), f"/namespaces/{ns_id}/agents/{row['agent_id']}"
    if rev is None:
        try:
            rev = (await c.post(path + "/deploy", {"development": True}))["id"]
        except occ.OccError as e:
            return await _failed(row, ns_id, e.code, e.message)
    deadline = time.monotonic() + settings().oce_deploy_timeout_s
    while True:
        await asyncio.sleep(POLL_S)
        if time.monotonic() > deadline:
            return await _failed(row, ns_id, "DEPLOY_TIMEOUT", "the deploy did not finish in time")
        try:
            d = await c.get(f"{path}/deployments/{rev}") or {}
            code = error_of(d.get("error"))["code"] if d.get("status") == "failed" else ""
            if code in SUPERSEDED:  # not a failure: follow the deploy that replaced this one
                rev = _newest(await c.get(path + "/revisions")).get("id") or rev
                continue
            if d.get("status") == "succeeded":
                agent = await c.get(path) or {}
        except occ.OccError as e:
            if e.status == 404:  # the Agent was removed meanwhile: nothing left to follow, and no slot held
                await _end(row, state="stopped", deployed_fp=None)
                return None
            log.warning("deployment %s of %s: %s", rev, row["agent_id"], e.code)
            continue  # OCC restarting: keep polling
        if code in STOPPED:  # stopped under the deploy (Console, or another process): not a failure, no stop
            return await _end(row, state="stopped", deployed_fp=None)
        if d.get("status") == "failed":
            return await _failed(row, ns_id, error_of(d.get("error")))
        if d.get("status") != "succeeded":
            continue
        if agent.get("activeRevisionId") == rev:
            cur = await store.update_agent(row["id"], state="running", deployed_revision_id=rev, error=None)
        elif agent.get("desiredRuntimeState") == "running" and agent.get("activeRevisionId"):
            # a later deploy won
            cur = await store.update_agent(row["id"], state="running", deployed_fp=None, error=None,
                                           deployed_revision_id=agent["activeRevisionId"])  # fmt: skip
        else:  # stopped right after it started (Console): not a failure
            cur = await store.update_agent(row["id"], state="stopped", deployed_fp=None)
        if cur is not None and cur["state"] == "running":
            await _still_current(cur, fp)
        return cur


async def _still_current(row: dict, fp: str) -> None:
    """The key or the values changed while this deploy ran (a sync plans nothing for a row that is deploying):
    queue the redeploy now, so the Agent does not run on the old key until the next reconcile."""
    ns = await store.get_ns(row["ws_key"])
    if ns and ns.get("key_fp") and deploy_fp(row["conf_fp"], ns["key_fp"]) != fp:
        occ_agents.schedule(row["ws_key"], [row["agent_key"]])


def _newest(revisions: list | None) -> dict:
    """OCC lists an Agent's revisions newest first."""
    return (
        revisions[0] if isinstance(revisions, list) and revisions and isinstance(revisions[0], dict) else {}
    )


def _pending(revisions: list, row: dict) -> str | None:
    """The id of the revision made for this row's deploy: OCC's newest one, when it is not the one we deployed
    last and was made after the row was marked (so an older failed one is never taken for it)."""
    newest = _newest(revisions)
    if not newest.get("id") or newest["id"] == row["deployed_revision_id"]:
        return None
    try:
        made = datetime.fromisoformat(str(newest.get("createdAt")).replace("Z", "+00:00"))
    except ValueError:
        return newest["id"]
    marked = row["deploy_requested_at"]
    return newest["id"] if not marked or (marked - made).total_seconds() <= SKEW_S else None


async def _adopt(row: dict, ns_id: str) -> dict | None:
    """A `deploying` row nobody follows here: follow the revision OCC made for it. None shows up (the process
    that marked the row died before it asked OCC) → after ADOPT_AFTER_S the row says what OCC says. While OCC
    does not answer, it asks again every POLL_S for as long as the row counts as deploying."""
    c, path, warned = occ.client(), f"/namespaces/{ns_id}/agents/{row['agent_id']}", False
    while True:
        try:
            rev = _pending(await c.get(path + "/revisions") or [], row)
            if rev or age(row["deploy_requested_at"]) >= ADOPT_AFTER_S:
                agent = {} if rev else await c.get(path) or {}
                break
        except occ.OccError as e:
            if e.status == 404:  # the Agent is gone: nothing to follow, and the row holds no slot
                return await _end(row, state="stopped", deployed_fp=None)
            if not warned:
                log.warning("following the deploy of %s: %s", row["agent_id"], e.code)
            warned = True
        await asyncio.sleep(POLL_S)
        cur = await store.get_agent(row["ws_key"], row["agent_key"])
        if cur is None or cur["id"] != row["id"] or not deploying(cur):
            return cur  # removed, or its deploy ended (or was called off, or is too old to follow) meanwhile
        row = cur
    if rev:
        return await _deploy(row, ns_id, row["deployed_fp"] or "", rev=rev)
    rev = agent.get("activeRevisionId")
    if (
        agent.get("desiredRuntimeState") == "running" and rev
    ):  # written only if nobody marked the row meanwhile
        return await _end(row, state="running", deployed_revision_id=rev, deployed_fp=None)
    return await _end(row, state="stopped", deployed_fp=None)


def _task(agent_id: str, coro, kind: str) -> asyncio.Task:
    t = _deploys[agent_id] = asyncio.create_task(coro, name=f"{kind}:{agent_id}")
    t.add_done_callback(lambda done: _deploys.pop(agent_id, None) if _deploys.get(agent_id) is done else None)
    return t


def start(row: dict, ns_id: str, fp: str) -> asyncio.Task:
    """This process's deploy of an Agent marked deploying (one at a time per Agent). A task that only follows
    (a run looked between the mark and now) is replaced: it finds the new revision by itself."""
    t = _deploys.get(row["agent_id"])
    if t is not None and not t.done() and t.get_name().startswith("deploy:"):
        return t
    return _task(row["agent_id"], _deploy(row, ns_id, fp), "deploy")


def follow(row: dict, ns_id: str) -> asyncio.Task:
    """The task that follows this Agent's deploy here: the running one, else a new one that adopts it."""
    t = _deploys.get(row["agent_id"])
    return t if t is not None and not t.done() else _task(row["agent_id"], _adopt(row, ns_id), "follow")


async def wait(row: dict, ns_id: str, wait_s: float) -> bool:
    """Wait for the Agent's deploy to end. True: it ended (read the row again); False: still deploying after
    `wait_s` (the deploy goes on)."""
    try:
        await asyncio.wait_for(asyncio.shield(follow(row, ns_id)), max(wait_s, 0))
    except TimeoutError:
        return False
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():  # the waiting run was cancelled, not the deploy task
            raise
    except Exception as e:  # noqa: BLE001  (Postgres or Redis failed under the deploy task)
        log.warning("deploy of %s: %s", row["agent_id"], type(e).__name__)
    return True


async def cancel(agent_id: str | None) -> None:
    """Stop following an Agent's deploy here (the Agent is being removed)."""
    t = _deploys.pop(agent_id, None) if agent_id else None
    if t is not None and not t.done():
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)


async def resume() -> int:
    """After a restart: follow every deploy a row still says is under way → how many. Never raises."""
    n = 0
    try:
        for row in await store.list_agents():
            ns = (
                await store.get_ns(row["ws_key"]) if row["state"] == "deploying" and row["agent_id"] else None
            )
            if ns and row["agent_id"] not in _deploys:
                follow(row, ns["namespace_id"])
                n += 1
    except Exception as e:  # noqa: BLE001  (Postgres not ready: the first sync follows them)
        log.warning("resume: %s", type(e).__name__)
    return n
