"""Namespaces (docs/OCE-API.md#namespaces): one per team, project, or both, with their own OpenAI key, limits and
authz-svc. Each is also a Namespace in OpenClaw Enterprise, made by the same sync as a DoubleA workspace's."""

import asyncio
import contextlib
import logging
import shutil
import uuid
from collections.abc import Callable

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, func, or_, select, update

from ..config import settings
from ..db import Session
from ..features import runs as run_api
from ..models import (
    ACTIVE,
    Agent,
    Approval,
    BootstrapItem,
    HarnessProfile,
    PromptVersion,
    Run,
    RunCounter,
    RunEvent,
    Skill,
    Space,
    TaskGroup,  # fmt: skip
)
from ..models.control import GROUP_LIVE
from ..utils import audit, crypto, egress, models, occ, occ_store, occ_sync, spaces
from .auth import Caller, In, need, open_space, within
from .errors import ApiError, conflict, invalid, not_found
from .schemas import AuthzIn, Limits, NamespaceIn, NamespacePatch, OpenAIIn

log = logging.getLogger("oce.control")
router = APIRouter(prefix="/namespaces", tags=["namespaces"])
STOP_WAIT_S = 30
_background: set[asyncio.Task] = set()


def later(coro) -> None:
    """Work that the answer does not wait for."""
    t = asyncio.create_task(coro)
    _background.add(t)
    t.add_done_callback(_background.discard)


def openai_out(space: Space) -> dict:
    own, conf, env = bool(space.openai_secret), space.openai or {}, models.env_conf()
    return {
        "configured": own or bool(env["api_key"]),
        "key_source": "namespace" if own else "installation",
        "key_hint": conf.get("key_hint"),
        "base_url": (conf.get("base_url") if own else env["base_url"]) or models.DEFAULT_BASE_URL,
        **spaces.openai_models(space, env),  # what runs use
    }


def authz_out(space: Space) -> dict:
    """The authz-svc that decides for this namespace: its own, or the installation's."""
    s = settings()
    if space.authz:
        return {**space.authz, "source": "namespace", "token_set": bool(space.authz_secret)}
    if s.authz_url:
        return {"url": s.authz_url, "on_error": s.authz_on_error, "source": "installation",
                "token_set": bool(s.authz_token)}  # fmt: skip
    return {"url": None, "source": "none", "token_set": False}


def out(space: Space, ns: dict | None = None) -> dict:
    console = settings().console_url
    link = f"{console}/console/agents?namespace={ns['namespace_id']}" if console and ns else None
    return {
        "id": str(space.id), "key": space.key, "name": space.name, "labels": space.labels, "status": space.status,
        "limits": spaces.limits(space), "openai": openai_out(space), "authz": authz_out(space),
        "oce": {"namespace_id": ns["namespace_id"] if ns else None, "console_url": link},
        "created_at": space.created_at, "updated_at": space.updated_at,
    }  # fmt: skip


async def view(space: Space) -> dict:
    return out(space, await occ_store.get_ns(str(space.id)))


# ---- the parts, also used by the bootstrap file ----
def openai_values(body: OpenAIIn, space: Space | None) -> dict:
    """The columns to write, or what is wrong with them next to what `space` has stored."""
    key = body.api_key.get_secret_value() if body.api_key else None
    has_own = bool(key or (space and space.openai_secret))
    old = dict((space.openai if space else None) or {})
    sent = body.model_fields_set
    conf = {
        "base_url": (body.base_url.rstrip("/") if body.base_url else None) if "base_url" in sent else old.get("base_url"),
        "models": [m.model_dump() for m in body.models] if body.models is not None else old.get("models"),
        "default_model": body.default_model if "default_model" in sent else old.get("default_model"),
        "key_hint": crypto.hint(key) if key else old.get("key_hint"),
    }  # fmt: skip
    if key and not conf["base_url"] and ("base_url" in sent or not (space and space.openai_secret)):
        # stored, so that a later OPENAI_BASE_URL never moves this key; a stored key without one is for OpenAI itself
        conf["base_url"] = settings().openai_base_url.rstrip("/") or None
    if conf["base_url"] and not has_own:
        raise invalid("base_url needs an own api_key: the installation's key is only sent to its own address")
    if not key and has_own and conf["base_url"] != old.get("base_url"):
        raise invalid(
            "send api_key together with a new base_url: a stored key is never sent to a new address"
        )
    installed = {m["id"]: m["efforts"] for m in models.env_conf()["models"]}
    ids = [m["id"] for m in conf["models"] or []] or [*installed]
    if len(set(ids)) != len(ids):
        raise invalid("models: an id is there twice")
    if not has_own and (extra := [m for m in ids if m not in installed]):
        raise invalid(f"these models need an own api_key: {', '.join(extra)}. The installation's key is for "
                      f"{', '.join(installed)}", {"models": extra})  # fmt: skip
    for m in [] if has_own else conf["models"] or []:
        if extra := [e for e in m["efforts"] if e not in installed[m["id"]]]:
            raise invalid(f"these efforts of {m['id']} need an own api_key: {', '.join(extra)}. The installation's key "
                          f"is for {', '.join(installed[m['id']]) or 'no effort'}",
                          {"models": [m["id"]], "efforts": extra})  # fmt: skip
    if conf["default_model"] and conf["default_model"] not in ids:
        raise invalid(f"default_model '{conf['default_model']}' is not one of the enabled models")
    values = {"openai": {k: v for k, v in conf.items() if v}}
    if key:
        values["openai_secret"] = crypto.seal(key)
    return values


async def check_openai(body: OpenAIIn, space: Space | None) -> dict:
    """Check the settings before anything is stored, also the address and the key → the columns to write."""
    values = openai_values(body, space)
    conf = values["openai"]
    base = conf.get("base_url") or models.DEFAULT_BASE_URL
    if conf.get("base_url"):
        await egress.check(base)
    if body.api_key and body.verify_key:
        enabled = conf.get("models") or models.env_conf()["models"]
        await verify_key(body.api_key.get_secret_value(), base, [m["id"] for m in enabled])
    return values


async def verify_key(key: str, base_url: str, want: list[str]) -> None:
    """`GET <base_url>/models` with the key: it works, and it may use the enabled models."""
    r = await egress.request(
        "GET", f"{base_url}/models", headers={"Authorization": f"Bearer {key}"}, timeout_s=20
    )
    if r.status_code in (401, 403):
        raise ApiError(422, "openai_key_refused", f"{egress.parse(base_url)[1]} refused this key")
    if r.status_code != 200:
        raise ApiError(502, "openai_unavailable", f"{base_url}/models answered {r.status_code}: send verify=false to "
                       "store the key without the check")  # fmt: skip
    try:
        have = {str(m.get("id")) for m in r.json()["data"]}
    except ValueError, KeyError, TypeError, AttributeError:
        raise ApiError(502, "openai_unavailable", f"{base_url}/models did not answer like OpenAI") from None
    if missing := [m for m in want if m not in have]:
        raise invalid(f"this key cannot use: {', '.join(missing)}", {"models": missing})


def authz_values(body: AuthzIn, space: Space | None) -> dict:
    old = (space.authz if space else None) or {}
    values: dict = {"authz": body.model_dump(exclude={"token"})}
    if body.token:
        values["authz_secret"] = crypto.seal(body.token.get_secret_value())
    elif space and space.authz_secret and egress.origin(old.get("url") or "") != egress.origin(body.url):
        if "token" not in body.model_fields_set:
            raise invalid("send the token again: the stored one is never sent to another host. An authz-svc without "
                          "one: send \"token\": null")  # fmt: skip
        values["authz_secret"] = None
    return values


def limit_values(body: Limits) -> dict:
    return {k: v for k, v in body.model_dump().items() if v is not None}


async def save(space_id: uuid.UUID, change: Callable[[Space], dict] | None = None, **values) -> Space:
    """`change` gives the values that depend on what is stored. It gets the locked row: the one that the request began
    with may be old by now, and a secret must not meet the address of another call."""
    async with Session() as db:
        row = await db.get(Space, space_id, with_for_update=True)
        if row is None:
            raise not_found("namespace")
        for k, v in (values | (change(row) if change else {})).items():
            setattr(row, k, v)
        await db.commit()
        return row


async def sync(space_id: uuid.UUID) -> None:
    """The settings changed: forget what is cached and carry them to OpenClaw Enterprise."""
    if occ.client().configured:
        with contextlib.suppress(Exception):  # the reconcile loop brings it later
            await occ_sync.sync_workspace(str(space_id))


async def create(body: NamespaceIn, actor: str) -> Space:
    if await spaces.find(body.key):
        raise conflict(f"namespace '{body.key}' exists")
    values: dict = {"labels": body.labels, "name": body.name or body.key}
    if body.limits:
        values["limits"] = limit_values(body.limits)
    if body.openai:
        values |= await check_openai(body.openai, None)
    if body.authz:
        await egress.check(body.authz.url)
        values |= authz_values(body.authz, None)
    async with Session() as db:
        row = Space(key=body.key, **{"limits": {}, "openai": {}, **values})
        db.add(row)
        await db.commit()
    await audit.record(row.id, actor, "namespace.create", row.key, detail={"labels": row.labels})
    return row


async def set_openai(space: Space, body: OpenAIIn, actor: str) -> Space:
    checked = (await check_openai(body, space))["openai"].get("base_url")

    def change(row: Space) -> dict:
        values = openai_values(body, row)
        if body.api_key and values["openai"].get("base_url") != checked:  # the key was not meant for this one
            raise conflict("another call changed base_url at the same moment: read it and try again")
        return values

    row = await save(space.id, change)
    await models.forget(str(space.id))
    changed = {
        "new_key": body.api_key is not None,
        "models": [m["id"] for m in row.openai.get("models") or []],
    }
    await audit.record(space.id, actor, "openai.configure", space.key, detail=changed)
    return row


async def set_authz(space: Space, body: AuthzIn, actor: str) -> Space:
    await egress.check(body.url)
    row = await save(space.id, lambda row: authz_values(body, row))
    await audit.record(
        space.id, actor, "authz.configure", space.key, detail={"url": body.url, "on_error": body.on_error}
    )
    return row


# ---- routes ----
def all_namespaces(who: Caller) -> None:
    if who.namespaces is not None and "admin" not in who.scopes:
        raise ApiError(
            403, "forbidden", "this API key is limited to its namespaces: it cannot create or delete one"
        )


@router.get("", summary="List the namespaces this key may use")
async def list_namespaces(who: Caller = Depends(need("read")), label: list[str] = Query(
        default=[], description="key=value; more than one: all must match")) -> dict:  # fmt: skip
    q = select(Space).order_by(Space.key)
    for item in label:
        k, sep, v = item.partition("=")
        if not sep:
            raise invalid("label must be key=value")
        q = q.where(Space.labels[k].astext == v)
    async with Session() as db:
        rows = [s for s in (await db.scalars(q)).all() if who.sees(s.key)]
    return {"items": [await view(s) for s in rows]}


@router.post("", status_code=201, summary="Create a namespace")
async def create_namespace(body: NamespaceIn, who: Caller = Depends(need("configure"))) -> dict:
    all_namespaces(who)
    if (body.limits or body.authz) and not who.may("admin"):
        raise ApiError(403, "forbidden", "limits and authz need the scope 'admin'")
    space = await create(body, who.name)
    later(sync(space.id))
    return await view(space)


@router.get("/{namespace}", summary="One namespace")
async def get_namespace(at: In = Depends(within("read"))) -> dict:
    return await view(at.space)


@router.patch("/{namespace}", summary="Change name, labels or limits")
async def patch_namespace(body: NamespacePatch, at: In = Depends(within("configure"))) -> dict:
    values = {k: getattr(body, k) for k in ("name", "labels") if getattr(body, k) is not None}
    if body.limits is not None:
        if not at.who.may("admin"):
            raise ApiError(403, "forbidden", "limits need the scope 'admin'")
        values["limits"] = limit_values(body.limits)
    row = await save(at.space.id, **values) if values else at.space
    await audit.record(
        row.id, at.who.name, "namespace.change", row.key, detail={k: v for k, v in values.items()}
    )
    return await view(row)


@router.put("/{namespace}/openai", summary="Set the OpenAI key, base URL and enabled models")
async def put_openai(body: OpenAIIn, at: In = Depends(within("configure"))) -> dict:
    row = await set_openai(at.space, body, at.who.name)
    later(sync(row.id))
    return openai_out(row)


@router.delete(
    "/{namespace}/openai", status_code=204, summary="Remove the key; the installation's is used again"
)
async def delete_openai(at: In = Depends(within("configure"))) -> None:
    await save(at.space.id, openai={}, openai_secret=None)
    await models.forget(str(at.space.id))
    await audit.record(at.space.id, at.who.name, "openai.remove", at.space.key)
    later(sync(at.space.id))


@router.put(
    "/{namespace}/authz", summary="Set the authz-svc that decides for this namespace (admin)", tags=["authz"]
)
async def put_authz(body: AuthzIn, at: In = Depends(within("admin"))) -> dict:
    return authz_out(await set_authz(at.space, body, at.who.name))


@router.delete(
    "/{namespace}/authz",
    status_code=204,
    summary="Remove it; the installation's authz-svc decides (admin)",
    tags=["authz"],
)
async def delete_authz(at: In = Depends(within("admin"))) -> None:
    await save(at.space.id, authz=None, authz_secret=None)
    await audit.record(at.space.id, at.who.name, "authz.remove", at.space.key)


# ---- delete ----
async def _active(space_id: uuid.UUID) -> list[Run]:
    async with Session() as db:
        return list(
            (await db.scalars(select(Run).where(Run.workspace_id == space_id, Run.status.in_(ACTIVE)))).all()
        )


async def _stop_all(space_id: uuid.UUID, actor: str) -> None:
    async with Session() as db:
        await db.execute(update(TaskGroup).where(TaskGroup.space_id == space_id, TaskGroup.status.in_(GROUP_LIVE))
                         .values(status="canceled", finished_at=func.now()))  # fmt: skip
        await db.commit()
    for _ in range(STOP_WAIT_S):
        live = await _active(space_id)
        if not live:
            return
        for run in live:
            with contextlib.suppress(Exception):  # it ended in this moment, or its process is gone
                await run_api.runs_control(str(run.id), "stop", actor)
        await asyncio.sleep(1)
    raise conflict("runs are still stopping: try again in a moment")


async def _drop_empty(namespace_id: str) -> None:
    """OCE's Namespace, without agents by now. OCE may refuse while it still makes or clears it. What stays costs nothing,
    and the log names it."""
    for wait_s in (0, 1, 3, 6):
        await asyncio.sleep(wait_s)
        try:
            return await occ.client().delete(f"/namespaces/{namespace_id}")
        except occ.OccError as e:
            if e.status == 404:
                return None
            why = e.code
    log.warning("OpenClaw Enterprise keeps the empty Namespace %s: %s", namespace_id, why)


async def _leave_oce(space_id: uuid.UUID) -> None:
    """Take the namespace out of OpenClaw Enterprise. Its agents must go: else 503, and the caller tries again."""
    key, ns = str(space_id), None
    if occ.client().configured:  # also when nothing is known of it yet: a sync may be making it right now
        res = await occ_sync.leave(key)
        if left := res.get("error") or ("busy" if res.get("busy") else None):
            raise ApiError(
                503, "oce_unavailable", f"OpenClaw Enterprise did not remove the namespace's agents: {left}"
            )
        ns = await occ_store.get_ns(key)
    if ns:
        await _drop_empty(ns["namespace_id"])
    await occ_store.delete_ns(key)


async def remove(space: Space, force: bool, actor: str) -> None:
    async with Session() as db:
        groups = await db.scalar(select(func.count()).select_from(TaskGroup).where(
            TaskGroup.space_id == space.id, TaskGroup.status.in_(GROUP_LIVE)))  # fmt: skip
    live = len(await _active(space.id))
    if (groups or live) and not force:
        raise conflict(f"{groups} task groups and {live} runs are still going: stop them, or send force=true",
                       {"task_groups": groups, "runs": live})  # fmt: skip
    await save(space.id, status="deleting")
    await _stop_all(space.id, actor)
    async with Session() as db:  # the sync takes disabled agents out of OCE
        await db.execute(update(Agent).where(Agent.workspace_id == space.id).values(status="disabled"))
        await db.commit()
    await _leave_oce(space.id)
    ending = f"%-{space.id.hex[-spaces.ENDING:]}"
    async with Session() as db:
        runs = select(Run.id).where(Run.workspace_id == space.id)
        await db.execute(delete(RunEvent).where(RunEvent.run_id.in_(runs)))
        await db.execute(
            delete(RunEvent).where(
                RunEvent.run_id.in_(select(TaskGroup.id).where(TaskGroup.space_id == space.id))
            )
        )
        await db.execute(delete(Approval).where(Approval.run_id.in_(runs)))
        await db.execute(delete(Run).where(Run.workspace_id == space.id))
        await db.execute(delete(RunCounter).where(RunCounter.workspace_id == space.id))
        keys = select(Agent.key).where(Agent.workspace_id == space.id)
        await db.execute(delete(PromptVersion).where(PromptVersion.agent_key.in_(keys)))
        await db.execute(delete(Agent).where(Agent.workspace_id == space.id))
        for table in (Skill, HarnessProfile):
            await db.execute(delete(table).where(table.key.like(ending)))
        # resources, task groups, schedules and deliveries go with it
        await db.execute(delete(Space).where(Space.id == space.id))
        # the bootstrap file makes all of it again, also when somebody else made a namespace with this key before
        at = f"namespaces/{space.key}"
        await db.execute(delete(BootstrapItem).where(or_(
            BootstrapItem.path == at, BootstrapItem.path.startswith(at + "/", autoescape=True))))  # fmt: skip
        await db.commit()
    folder = settings().runs_dir / "threads" / str(space.id)
    await asyncio.to_thread(shutil.rmtree, folder, ignore_errors=True)
    await models.forget(str(space.id))
    await audit.record(space.id, actor, "namespace.delete", space.key, detail={"force": force})


@router.delete("/{namespace}", status_code=204, summary="Delete a namespace and everything it holds")
async def delete_namespace(
    namespace: str, force: bool = False, who: Caller = Depends(need("configure"))
) -> None:
    all_namespaces(who)
    space = await open_space(namespace, who, deleting=True)  # again, after a delete that OCE interrupted
    await remove(space, force, who.name)
