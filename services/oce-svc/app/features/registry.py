"""Agent registry JSON-RPC (R23, R36, R90): agents with versioned prompts, the improver, `system.status`. The
skills and harness profiles they are made of are in features/catalog.py.

Every active agent is also an Agent in OpenClaw Enterprise (R90). `agents.upsert` writes the registry, then carries
it to OCE (utils/occ_sync.py). A new agent is made in all places or in none: when OCE does not take it, the
registry is put back and work-svc gets -32013, so it rolls back its `users` row. An edit of an agent that already
runs stays saved and says `oce.synced = false`; the reconcile loop finishes it. A changed profile makes a new
prompt version; runs keep the version they started with.

A create that fails after the registry took it can leave a row no agent has (work-svc rolled its `users` row back).
work-svc sends `new: true` with the save that has just made the `users` row: nothing of such a leftover is kept.
"""

import asyncio
import logging
import uuid
from typing import Any

from doublea_common.jsonrpc import INVALID_PARAMS, RpcError
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import scheduler
from ..config import settings
from ..db import Session
from ..models import Agent, HarnessProfile, PromptVersion, Skill
from ..prompts import enhancer
from ..prompts.assemble import render_profile, sha
from ..utils import models, occ, openai_text, spaces
from .catalog import CONFLICT, KEY, HarnessIn, SkillIn  # noqa: F401  (registers skills.*, harness.*)
from .execute import as_dict
from .rpc import not_found, rpc
lazy from ..utils import occ_agents, occ_resources, occ_store, occ_sync

log = logging.getLogger("oce.registry")

UNAVAILABLE = -32013  # work-svc answers 503
SYNC_WAIT_S = 90.0  # below work-svc's RPC timeout (120 s); a slower sync goes on in the background
ENHANCE_TIMEOUT_S = 100  # the same: the improver's caller always gets our answer, not a timeout of its own
# what `_put_back` restores on a row that existed before a save that OCE did not take
KEPT = ("name", "description", "kind", "status", "harness_key", "skills", "prompt_version", "can_propose_agents",
        "workspace_id", "model", "effort", "tools", "plugins")  # fmt: skip
NOT_TAKEN = "OpenClaw Enterprise did not take the agent"
STILL_SYNCING = "OpenClaw Enterprise is still working on this workspace"
SET_UP_OPENAI = "Set up OpenAI first (Organization settings → OpenAI)"
RUN_IN_FLIGHT = "a run is still using it: it leaves OpenClaw Enterprise when the run ends"
_running: set[asyncio.Task] = set()  # syncs that outlived their caller's wait


class AgentIn(BaseModel):
    key: str = Field(pattern=KEY)
    name: str = Field(min_length=1, max_length=200)
    description: str = ""
    harness_key: str = "chat-safe"
    skills: list[str] = []
    profile: dict[str, Any] | None = (
        None  # structured layer 2 (role, goals, do, dont, output_format, examples)
    )
    instructions: str | None = None  # plain text instead of a profile (becomes the role)
    kind: str = Field(default="custom", pattern=r"^(custom|system)$")
    # R90. A field that is not sent keeps the stored value (for `new: true` it gets None / false, see `save`).
    # model None = the workspace default model; effort None = that model's default effort. can_propose_agents
    # None = keep (work-svc sends it only for an admin).
    model: str | None = Field(default=None, max_length=120)
    effort: str | None = Field(default=None, pattern=r"^(none|minimal|low|medium|high|xhigh|max)$")
    can_propose_agents: bool | None = None
    tools: list[str] = []  # R91, only used in a control namespace (control/agents.py)
    plugins: list[str] = []


def agent_out(a: Agent, pv: PromptVersion | None = None) -> dict:
    d = as_dict(a)
    if pv:
        d["prompt"] = {"version": pv.version, "profile": pv.profile, "body": pv.body, "hash": pv.hash}
    return d


async def _current(db, a: Agent) -> PromptVersion | None:
    return await db.scalar(select(PromptVersion).where(PromptVersion.agent_key == a.key,
                                                       PromptVersion.version == a.prompt_version))  # fmt: skip


def _ws(workspace_id: Any) -> str:
    try:
        return str(uuid.UUID(str(workspace_id)))
    except ValueError:
        raise RpcError(INVALID_PARAMS, "workspace_id must be a workspace id (uuid)") from None


@rpc.method("agents.list")
async def agents_list(workspace_id: str | None = None) -> list[dict]:
    """Every agent, or only the ones whose home is this workspace."""
    q = select(Agent).order_by(Agent.key)
    if workspace_id is not None:
        q = q.where(Agent.workspace_id == uuid.UUID(_ws(workspace_id)))
    async with Session() as db:
        return [agent_out(a) for a in (await db.execute(q)).scalars()]


def derived_role(name: str, description: str | None) -> str:
    """The role `save` writes when no profile is given."""
    return (description or f"You are {name}.").strip()


@rpc.method("agents.get")
async def agents_get(key: str) -> dict:
    """The agent + its current prompt. `prompt.profile` is None when save derived it from the description,
    so an edit form leaves Role empty and the role keeps following the description."""
    async with Session() as db:
        a = await db.get(Agent, key)
        if a is None:
            raise not_found(f"agent '{key}'")
        d = agent_out(a, await _current(db, a))
    prof = (d.get("prompt") or {}).get("profile")
    if prof and set(prof) == {"role"} and prof["role"] == derived_role(a.name, a.description):
        d["prompt"]["profile"] = None
    return d


def check_model(conf: dict, model: str | None, effort: str | None) -> None:
    """A chosen model must be enabled in the workspace, and a chosen effort must be one of that model's (of the
    workspace default model when no model is chosen)."""
    enabled = {m["id"]: m for m in conf.get("models") or [] if m.get("id")}
    if model is not None and model not in enabled:
        raise RpcError(INVALID_PARAMS, f"model '{model}' is not enabled: enable it {models.where(conf)}, or choose "
                                       "another model")  # fmt: skip
    if effort is None:
        return
    m = enabled.get(model or conf.get("default_model") or "") or next(iter(enabled.values()), None)
    if m is not None and effort not in [e for e in m.get("efforts") or [] if e in models.EFFORTS]:
        raise RpcError(
            INVALID_PARAMS, f"effort '{effort}' is not enabled for {m['id']}: choose another effort"
        )


async def _last_version(db, key: str) -> int:
    return await db.scalar(select(func.max(PromptVersion.version)).where(PromptVersion.agent_key == key)) or 0


async def _version(db, key: str, version: int) -> PromptVersion | None:
    return await db.scalar(select(PromptVersion).where(PromptVersion.agent_key == key,
                                                       PromptVersion.version == version))  # fmt: skip


async def _older(db, key: str, version: int) -> list[PromptVersion]:
    q = select(PromptVersion).where(PromptVersion.agent_key == key, PromptVersion.version < version)
    return list((await db.execute(q)).scalars())


async def save(a_in: AgentIn, ws: str, conf: dict, created_by: str | None = None,
               new: bool = False) -> tuple[dict, dict]:  # fmt: skip
    """Check, then write the registry row and its prompt version → (the agent, `undo`). Nothing is written when a
    check fails. `undo` = {was_active, before (the row's old values, None for a new row), made (the prompt version
    this save added, or None), took (the row came from another workspace)}: what `_put_back` needs.

    `new`: no agent had this key until now, so a row that is here is a leftover and gives the new agent nothing:
    a field that is not sent gets its default (not the leftover's value), and a leftover that is not active moves
    to this workspace instead of -32009. An active row of another workspace is always refused."""
    profile = a_in.profile or {
        "role": (a_in.instructions or a_in.description or f"You are {a_in.name}.").strip()
    }
    body, sent = render_profile(a_in.name, profile), a_in.model_fields_set
    async with Session() as db:
        if await db.get(HarnessProfile, a_in.harness_key) is None:
            raise not_found(f"harness '{a_in.harness_key}'")
        # the row lock: a second save of this agent waits for our commit, then makes the next prompt version
        a = await db.get(Agent, a_in.key, with_for_update=True)
        was_active = a is not None and a.status == "active"
        took = a is not None and a.workspace_id is not None and str(a.workspace_id) != ws
        if took and (was_active or not new):
            raise RpcError(
                CONFLICT, f"the agent key '{a_in.key}' is used in another workspace: choose another key"
            )
        before = {f: getattr(a, f) for f in KEPT} if a is not None else None
        old = None if new else a  # where a field that is not sent gets its value from
        model = models.bare(a_in.model) if "model" in sent else (old.model if old else None)
        effort = a_in.effort if "effort" in sent else (old.effort if old else None)
        flag = a_in.can_propose_agents
        if flag is None:
            flag = bool(old and old.can_propose_agents)
        if not was_active:  # OCE gets a new Agent: that needs the key and a model (-32012 without them)
            models.require_key(conf)
            models.pick(conf, None, None)
        # an unchanged choice is never re-checked
        if not was_active or (model, effort) != (a.model, a.effort):
            if conf.get("unknown"):
                raise models.ModelUnavailable()
            check_model(conf, model, effort)
        if a is None:
            a = Agent(key=a_in.key, name=a_in.name, prompt_version=0)
            db.add(a)
        a.name, a.description, a.harness_key = a_in.name, a_in.description, a_in.harness_key
        a.skills, a.kind, a.status, a.can_propose_agents = a_in.skills, a_in.kind, "active", flag
        a.workspace_id, a.model, a.effort = uuid.UUID(ws), model, effort
        a.tools, a.plugins = a_in.tools, a_in.plugins
        # a row of another workspace: its prompt is not ours, so this save always makes its own version
        cur, made = (await _current(db, a) if a.prompt_version and not took else None), None
        if cur is None or cur.hash != sha(body):
            made = a.prompt_version = await _last_version(db, a.key) + 1
            cur = PromptVersion(agent_key=a.key, version=made, profile=profile, body=body, hash=sha(body),
                                created_by=created_by)  # fmt: skip
            db.add(cur)
        await db.commit()
        return agent_out(a, cur), {"was_active": was_active, "before": before, "made": made, "took": took}


async def _put_back(key: str, undo: dict) -> None:
    """OCE did not take a new agent: the registry is as before the save (a new row and its prompt version are
    deleted; a disabled row gets its old values back and is disabled again)."""
    async with Session() as db:
        a = await db.get(Agent, key)
        if a is not None and undo["before"] is None:
            await db.delete(a)
        elif a is not None:
            for f, v in undo["before"].items():
                setattr(a, f, v)
        if undo["made"] is not None and (pv := await _version(db, key, undo["made"])) is not None:
            await db.delete(pv)
        await db.commit()


async def _forget(key: str, version: int) -> None:
    """The row came from another workspace: its prompt versions from before this save are deleted, so the new
    owner never reads them (`agents.prompt_versions`). Never raises: the agent is made either way."""
    try:
        async with Session() as db:
            for pv in await _older(db, key, version):
                await db.delete(pv)
            await db.commit()
    except Exception as e:  # noqa: BLE001
        log.warning("old prompt versions of %s not deleted: %s", key, type(e).__name__)


async def _sync(ws: str) -> dict:
    """Carry the workspace's registry to OpenClaw Enterprise now → utils/occ_sync.sync_workspace's answer. Never
    raises: `error` says why OCE was not updated. A sync slower than SYNC_WAIT_S goes on in the background."""
    task = asyncio.create_task(occ_sync.sync_workspace(ws))
    _running.add(task)
    task.add_done_callback(_running.discard)
    try:
        return await asyncio.wait_for(asyncio.shield(task), SYNC_WAIT_S)
    except TimeoutError:
        return {"error": STILL_SYNCING, "busy": True}
    except Exception as e:  # noqa: BLE001  (Postgres or Redis failed mid-sync: the reconcile loop retries)
        log.warning("sync %s: %s", ws, type(e).__name__)
        return {"error": "OpenClaw Enterprise could not be updated right now"}


def _later(ws: str) -> None:
    """One more sync in the background: it removes what a refused create may have left in OCE."""
    task = asyncio.create_task(_sync(ws))
    _running.add(task)
    task.add_done_callback(_running.discard)


def _why(res: dict, conf: dict, key: str) -> str:
    """Why OCE does not hold the agent `key` after a sync, in words for a person: the whole sync failed, or OCC
    refused this one agent (`errors`), or the sync is still at work."""
    why = res.get("error") or (res.get("errors") or {}).get(key)
    if why:
        return str(why)
    if res.get("busy"):
        return STILL_SYNCING
    if not conf.get("api_key") or not conf.get("models"):
        return SET_UP_OPENAI
    return NOT_TAKEN


@rpc.method("agents.upsert")
async def agents_upsert(
    agent: dict, workspace_id: str, created_by: str | None = None, new: bool | None = False
) -> dict:
    """Create or edit an agent: the registry, then OpenClaw Enterprise (R90). The answer gains `oce` {state,
    synced, agent_id, namespace_id, reason}. `new` (true: work-svc has just made the agent's `users` row): see
    `save`. Errors: -32602 a bad field or a model that is not enabled, -32004 unknown harness, -32009 the key
    belongs to another workspace, and for an agent that was not active before: -32012 OpenAI is not set up,
    -32013 OCE did not take it (nothing is saved; the message says why, and work-svc shows it as it is)."""
    if new is not None and not isinstance(new, bool):
        raise RpcError(INVALID_PARAMS, "new must be true or false")
    a_in, ws = AgentIn.model_validate(agent), _ws(workspace_id)
    named = {a_in.key, a_in.harness_key, *a_in.skills}
    async with Session() as db:
        if theirs := named - await spaces.shared(db, named):
            raise RpcError(INVALID_PARAMS, f"used by a control namespace: {', '.join(sorted(theirs))}")
    conf = await models.workspace_conf(ws)
    out, undo = await save(a_in, ws, conf, created_by, bool(new))
    res = await _sync(ws)
    item = next((x for x in res.get("agents") or [] if x.get("key") == a_in.key and x.get("agent_id")), None)
    if item is None and not undo["was_active"]:
        why = _why(res, conf, a_in.key)
        try:
            await _put_back(a_in.key, undo)
        finally:
            _later(ws)
        # a disabled agent that a person enables again exists: only a new one "was not created"
        what = "created" if undo["before"] is None or new else "enabled again"
        raise RpcError(UNAVAILABLE, f"{why}: the agent was not {what}")
    if undo["took"]:
        await _forget(a_in.key, undo["made"])
    out["oce"] = {"state": item["state"] if item else "absent", "synced": item is not None,
                  "agent_id": item["agent_id"] if item else None, "namespace_id": res.get("namespace"),
                  "reason": None if item else _why(res, conf, a_in.key)}  # fmt: skip
    return out


@rpc.method("agents.disable")
async def agents_disable(key: str, workspace_id: str) -> dict:
    """Disable an agent: new runs are refused from now, then its Agent leaves OpenClaw Enterprise. The disable
    holds even when OCE is down (the reconcile loop removes the Agent later). `oce` = {removed, reason}."""
    ws = _ws(workspace_id)
    async with Session() as db:
        a = await db.get(Agent, key)
        if a is None:
            raise not_found(f"agent '{key}'")
        if a.workspace_id is not None and str(a.workspace_id) != ws:
            raise RpcError(CONFLICT, f"agent '{key}' belongs to another workspace")
        a.status = "disabled"
        await db.commit()
        out = agent_out(a)
    res = await _sync(ws)
    try:
        left = await occ_store.get_agent(ws, key)
    except Exception as e:  # noqa: BLE001  (unknown: say so, the reconcile loop removes it)
        log.warning("disable %s: %s", key, type(e).__name__)
        left = {}
    removed = left is None
    reason = (
        None if removed else str(res.get("error") or (STILL_SYNCING if res.get("busy") else RUN_IN_FLIGHT))
    )
    out["oce"] = {"removed": removed, "reason": reason}
    return out


@rpc.method("agents.prompt_versions")
async def agents_prompt_versions(key: str) -> list[dict]:
    async with Session() as db:
        q = select(PromptVersion).where(PromptVersion.agent_key == key).order_by(PromptVersion.version.desc())
        return [as_dict(p) for p in (await db.execute(q)).scalars()]


@rpc.method("agents.enhance_prompt")
async def agents_enhance_prompt(
    description: str, name: str | None = None, key: str | None = None, workspace_id: str | None = None
) -> dict:
    """Rough description → structured profile + diff against the current version. Nothing is saved.
    One direct OpenAI call with the workspace's key and default enabled model (R59; no workspace → the .env
    fallback). It needs no OCE Agent, so it also works in a workspace without agents (R90).
    """
    current, old_body = None, ""
    async with Session() as db:
        if key and (a := await db.get(Agent, key)) and (pv := await _current(db, a)):
            current, old_body, name = pv.profile, pv.body, name or a.name
        skills = sorted(await spaces.shared(db, (await db.execute(select(Skill.key))).scalars()))
    text = enhancer.request_text(description, name, current, skills)
    try:
        async with asyncio.timeout(ENHANCE_TIMEOUT_S):
            route = await models.route(workspace_id, None, None)
            raw = await openai_text.respond(route, enhancer.INSTRUCTIONS, text, timeout_s=ENHANCE_TIMEOUT_S)
    except TimeoutError:
        raise RpcError(UNAVAILABLE, openai_text.TOO_SLOW) from None
    try:
        parsed = enhancer.parse(raw)
    except ValueError:  # no JSON, or no role in it
        raise RpcError(UNAVAILABLE, "the model did not return a usable profile: try again") from None
    return enhancer.result(parsed, name or parsed.get("name") or "Agent", old_body)


def model_list(conf: dict) -> list[dict]:
    """The enabled models of a workspace's settings (never its key): id, efforts, default effort, default."""
    out = []
    for m in conf.get("models") or []:
        if m.get("id"):
            efforts = [e for e in m.get("efforts") or [] if e in models.EFFORTS]
            out.append({"id": m["id"], "efforts": efforts, "default_effort": m.get("default_effort"),
                        "default": m["id"] == conf.get("default_model")})  # fmt: skip
    return out


def console_link(console: str, namespace_id: str | None, agent_id: str | None = None) -> str | None:
    """A link into the OCE Console: the Agents list of a Namespace, or one Agent. The Console opens on the
    Namespace `default`, which is empty, so the link names the workspace's own. None: no Console address."""
    if not console or (agent_id and not namespace_id):
        return None
    path = f"{console}/console/agents" + (f"/{agent_id}" if agent_id else "")
    return path + (f"?namespace={namespace_id}" if namespace_id else "")


async def _namespace_name(namespace_id: str, ws: str) -> str:
    """The Namespace's name as OCE has it. OCC keeps the name of a deleted Namespace reserved, so one that was
    made again is `dw-<hex>-<n>`; while OCC does not answer, the usual name."""
    try:
        got = await occ.client().get(f"/namespaces/{namespace_id}")
    except occ.OccError:
        got = None
    return str((got or {}).get("name") or "") or occ_resources.namespace_name(ws)


@rpc.method("system.status")
async def system_status(workspace_id: str | None = None) -> dict:
    """OpenClaw Enterprise health, the Console link, the agent slots, and this workspace's Namespace, models and
    agents (R88, R90): one item per active agent with its state in OCE (absent, stopped, deploying, running,
    failed). work-svc passes the caller's workspace, so nobody sees another workspace's agents. No key ever.
    """
    s, client = settings(), occ.client()
    health = await client.health()
    connected = bool(health.get("ok"))
    console = s.console_url
    oce_out: dict[str, Any] = {"connected": connected, "occ_url": client.url,
                               "health": "ok" if connected else str(health.get("error") or "unknown"),
                               "console_url": console_link(console, None), "namespace": None}  # fmt: skip
    if connected and health.get("installation_id"):
        oce_out["installation_id"] = health["installation_id"]
    agents: list[dict] = []
    slots = {"max": s.oce_max_running_agents, "running": 0}  # running: over every workspace (a count only)
    if connected and workspace_id:
        try:
            ws = occ_resources.ws_key(workspace_id)
            ns = await occ_store.get_ns(ws)
            if ns and ns.get("namespace_id"):
                name = await _namespace_name(ns["namespace_id"], ws)
                oce_out["namespace"] = {"id": ns["namespace_id"], "name": name}
                oce_out["console_url"] = console_link(console, ns["namespace_id"])
            agents = [{**a, "console_url": console_link(console, a.get("namespace_id"), a.get("agent_id"))
                       if a.get("agent_id") else None} for a in await occ_agents.status(ws)]  # fmt: skip
            slots = await occ_agents.slots()
        except Exception as e:  # noqa: BLE001  (status must answer even when one part is down)
            log.warning("system.status: agents unreadable: %s", type(e).__name__)
    conf = await models.workspace_conf(workspace_id)
    return {"oce": oce_out, "sandbox_image": s.sandbox_image, "openai_key_fallback": bool(s.openai_api_key),
            "workers": scheduler.workers(), "slots": slots, "models": model_list(conf), "agents": agents}  # fmt: skip
