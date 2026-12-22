"""Agents of a namespace (docs/OCE-API.md#agents).

An agent is one row of the registry (features/registry.py) and one Agent in OpenClaw Enterprise. Unlike a DoubleA
workspace's agent it is saved also while OpenClaw Enterprise is down: `oce.synced` is then false and the reconcile
loop finishes it, so the same PUT can be sent again and again by a deploy script.
"""

import asyncio
import contextlib

from fastapi import APIRouter, Depends
from sqlalchemy import select

from ..db import Session
from ..features import registry
from ..models import Agent, Resource, Schedule, Skill, Space
from ..utils import audit, models, occ, occ_agents, occ_store, occ_sync, spaces
from .auth import In, within
from .errors import conflict, invalid, not_found
from .schemas import AgentIn, Key

router = APIRouter(prefix="/namespaces/{namespace}/agents", tags=["agents"])
HARNESS = "ask-default"  # app/seeds.py
SYNC_WAIT_S = 45
STATES = ("absent", "stopped", "deploying", "running", "failed")
OLD = "OpenClaw Enterprise still has this agent as it was before the last change: it is brought over later"


async def find(space: Space, key: str) -> Agent:
    async with Session() as db:
        a = await db.get(Agent, spaces.stored(space.id, key))
    if a is None or a.status != "active" or a.workspace_id != space.id:
        raise not_found(f"agent '{key}'")
    return a


async def skill_keys(space: Space, keys: list[str]) -> list[str]:
    """The stored keys of these skills: the namespace's own, else the installation's shared one."""
    own = {k: spaces.stored(space.id, k) for k in keys}
    async with Session() as db:
        have = set((await db.scalars(select(Skill.key).where(Skill.key.in_([*own, *own.values()])))).all())
        have -= set(own) - await spaces.shared(db, own)  # another namespace's, named by its stored key
    out = [own[k] if own[k] in have else k for k in keys]
    if missing := [k for k, s in zip(keys, out, strict=True) if s not in have]:
        raise invalid(f"unknown skills: {', '.join(missing)}", {"skills": missing})
    return list(dict.fromkeys(out))


async def check_parts(space: Space, body: AgentIn) -> None:
    """Plugins and tools an agent names must exist: a typo would otherwise show only when a task runs."""
    async with Session() as db:
        rows = (await db.scalars(select(Resource).where(Resource.space_id == space.id))).all()
    plugins = {r.key for r in rows if r.kind == "plugin"}
    services = {r.key: {t["name"] for t in r.spec["tools"]} for r in rows if r.kind == "service"}
    if missing := [p for p in body.plugins if p not in plugins]:
        raise invalid(f"unknown plugins: {', '.join(missing)}", {"plugins": missing})
    bad = []
    for t in body.tools:
        service, dot, tool = t.partition(".")
        if t in ("*", "web_search", "notify"):
            continue
        if not dot or service not in services or (tool != "*" and tool not in services[service]):
            bad.append(t)
    if bad:
        raise invalid(f"unknown tools: {', '.join(bad)}", {"tools": bad})


@spaces.upsert
async def put(space: Space, key: str, body: AgentIn, actor: str) -> dict:
    """Create or replace the agent in the registry. `carry` brings it to OpenClaw Enterprise."""
    await check_parts(space, body)
    stored = spaces.stored(space.id, key)
    async with Session() as db:
        old = await db.get(Agent, stored)
    row = registry.AgentIn(
        key=stored, name=body.name, description=body.description, harness_key=HARNESS,
        skills=await skill_keys(space, body.skills), instructions=body.instructions,
        profile=body.profile.model_dump() if body.profile else None, model=body.model, effort=body.effort,
        tools=body.tools, plugins=body.plugins, can_propose_agents=False,
    )  # fmt: skip
    conf = await models.workspace_conf(str(space.id))
    made, _ = await registry.save(row, str(space.id), conf, actor[:80], old is None or old.status != "active")
    await audit.record(
        space.id, actor, "agent.put", key, detail={"tools": body.tools, "plugins": body.plugins}
    )
    return made


async def carry(space: Space) -> dict:
    """Sync the namespace to OpenClaw Enterprise now → its answer; `error` says why it did not work."""
    if not occ.client().configured:
        return {"error": occ.NOT_CONFIGURED}
    task = asyncio.create_task(occ_sync.sync_workspace(str(space.id)))
    registry._running.add(task)
    task.add_done_callback(registry._running.discard)
    try:
        return await asyncio.wait_for(asyncio.shield(task), SYNC_WAIT_S)
    except TimeoutError:
        return {"error": registry.STILL_SYNCING}


async def synced(ws: str) -> set[str]:
    """The agents that OpenClaw Enterprise has as they are saved now: name, description, model, effort, OpenAI key.
    (The prompt, skills and tools are not there: oce-svc sends them with each run.)"""
    conf, ns = await models.workspace_conf(ws), await occ_store.get_ns(ws)
    if not conf.get("models"):
        return set()
    rows = {r["agent_key"]: r for r in await occ_store.list_agents(ws)}
    return {a["key"] for a in await occ_store.registry_agents(ws) if occ_agents._current(
        rows.get(a["key"]), ns, conf, a, *models.pick(conf, a["model"], a["effort"]))}  # fmt: skip


async def states(space: Space) -> dict[str, dict]:
    """What OpenClaw Enterprise says about each agent, by stored key, and `synced`. Empty while it is not readable."""
    with contextlib.suppress(Exception):
        current = await synced(str(space.id))
        return {a["key"]: {**a, "synced": bool(a["agent_id"]) and a["key"] in current}
                for a in await occ_agents.status(str(space.id))}  # fmt: skip
    return {}


def out(space: Space, a: dict, oce: dict | None, why: str | None = None) -> dict:
    st = oce or {}
    ns, agent_id, current = st.get("namespace_id"), st.get("agent_id"), st.get("synced", False)
    behind = None if current else why or (OLD if agent_id else None)
    return {
        "key": spaces.shown(space.id, a["key"]), "name": a["name"], "description": a["description"],
        "skills": [spaces.shown(space.id, s) for s in a["skills"]], "tools": a["tools"], "plugins": a["plugins"],
        "model": a["model"], "effort": a["effort"], "prompt_version": a["prompt_version"],
        "oce": {"synced": current, "state": st.get("state") or "absent", "agent_id": agent_id,
                "reason": behind or st.get("reason") or _text(st.get("error")),
                "console_url": registry.console_link(registry.settings().console_url, ns, agent_id)
                if agent_id else None},
        "created_at": a["created_at"], "updated_at": a["updated_at"],
    }  # fmt: skip


def _text(error) -> str | None:
    return (error.get("message") if isinstance(error, dict) else error) or None


async def view(space: Space, key: str, why: str | None = None) -> dict:
    a = await registry.agents_get(spaces.stored(space.id, key))
    shown = out(space, a, (await states(space)).get(a["key"]), why)
    return {**shown, "profile": (a.get("prompt") or {}).get("profile")}


@router.get("", summary="List agents; one agent's own GET has its prompt too")
async def list_agents(at: In = Depends(within("read"))) -> dict:
    rows = [a for a in await registry.agents_list(str(at.space.id)) if a["status"] == "active"]
    st = await states(at.space)
    return {"items": [out(at.space, a, st.get(a["key"])) for a in rows]}


@router.get("/{agent}", summary="One agent, with its prompt and its state in OpenClaw Enterprise")
async def get_agent(agent: str, at: In = Depends(within("read"))) -> dict:
    await find(at.space, agent)
    return await view(at.space, agent)


@router.put("/{agent}", summary="Create an agent, or replace it")
async def put_agent(agent: Key, body: AgentIn, at: In = Depends(within("configure"))) -> dict:
    made = await put(at.space, agent, body, at.who.name)
    res = await carry(at.space)
    why = res.get("error") or (res.get("errors") or {}).get(made["key"])
    return await view(at.space, agent, str(why) if why else None)


@router.delete("/{agent}", status_code=204, summary="Delete an agent; runs that go on finish first")
async def delete_agent(agent: str, at: In = Depends(within("configure"))) -> None:
    a = await find(at.space, agent)
    async with Session() as db:
        q = select(Schedule.key).where(Schedule.space_id == at.space.id, Schedule.agent == agent)
        if used := (await db.scalars(q.order_by(Schedule.key))).all():
            raise conflict(
                f"agent '{agent}' is used by schedules: {', '.join(used)}", {"schedules": list(used)}
            )
        row = await db.get(Agent, a.key, with_for_update=True)
        row.status = "disabled"
        await db.commit()
    await audit.record(at.space.id, at.who.name, "agent.delete", agent)
    if await occ_store.get_agent(str(at.space.id), a.key):
        await carry(at.space)  # the reconcile loop removes it when this does not work now
