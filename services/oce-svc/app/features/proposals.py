"""Agent proposals (R32): an agent that may design agents proposes one, a person accepts it in work-svc.

The designer is any agent saved with `can_propose_agents` (an admin ticks "May design new agents", R90). Only such
an agent is offered the `agents_propose` tool, and only while Cedar gives it `context_read` (tools.py `available`);
its key and the run's kind do not matter. The tool writes a proposal here. It cannot create anything: work-svc's
accept route checks Cedar `agent.manage` (or `agent.create` on each team) for the person, then runs the normal
create flow (`agents.upsert` here, then the `users` row) and marks the proposal accepted.

A model wrote the proposal, so nothing in it is trusted. It is checked when the agent makes it (`create`) and
again every time it is read (`out`: list, get and decide, so also at accept): only the profile fields, each in its
own shape; only skills that exist; only a harness an agent may propose. A row that was stored before these checks,
or whose skill or harness is gone since, can therefore still be listed, rejected and accepted.

A proposal has no `can_propose_agents`, model or effort field, so an accepted agent never gets the flag by itself
(an admin sets it) and starts on the workspace's default model. No agent is built in (R89) and the key
`orchestrator` stays reserved: it cannot be proposed.
"""

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from doublea_common.jsonrpc import RpcError
from sqlalchemy import select

from ..db import Session
from ..models import AgentProposal, HarnessProfile, Skill
from ..prompts.assemble import render_profile
from ..utils import spaces
from ..utils.events import emit
from .execute import as_dict
from .rpc import not_found, rpc
from .tools import HARNESSES

log = logging.getLogger("oce.proposals")
PROFILE = ("role", "goals", "do", "dont", "output_format", "examples")
RESERVED = frozenset({"orchestrator"})  # keys nobody may create (work-svc agents.py refuses them too)
DEFAULT_HARNESS = "chat-safe"
MAX_SKILLS = 10


def _texts(v: Any) -> list[str]:
    """The non-empty texts of a list; [] for anything that is not a list."""
    return [x.strip() for x in v if isinstance(x, str) and x.strip()] if isinstance(v, list) else []


def profile_of(a: Any) -> dict:
    """The profile fields of `a` in the shapes prompts/assemble.render_profile takes: role and output_format as
    text, goals / do / dont as lists of texts, examples as a list of objects. A field in another shape (a number
    where a list belongs) is dropped, and so is every field that is not a profile field."""
    a = a if isinstance(a, dict) else {}
    out: dict = {}
    for f in ("role", "output_format"):
        if isinstance(v := a.get(f), str) and v.strip():
            out[f] = v.strip()
    for f in ("goals", "do", "dont"):
        if items := _texts(a.get(f)):
            out[f] = items
    v = a.get("examples")
    if isinstance(v, list) and (examples := [x for x in v if isinstance(x, dict)]):
        out["examples"] = examples
    return out


def skills_of(v: Any, known: set[str]) -> tuple[list[str], list[str]]:
    """→ (the skill keys that exist, the ones that do not). Only texts count, each once, MAX_SKILLS at most."""
    keys = list(dict.fromkeys(_texts(v)))[:MAX_SKILLS]
    return [s for s in keys if s in known], [s for s in keys if s not in known]


def harness_of(v: Any, known: set[str]) -> str:
    """The harness a proposal may name: one of tools.HARNESSES that exists. Anything else → chat-safe."""
    return v if isinstance(v, str) and v in HARNESSES and v in known else DEFAULT_HARNESS


async def _known(db) -> tuple[set[str], set[str]]:
    """The skill keys (without those of control namespaces) and the harness keys that exist now."""
    skills = await spaces.shared(db, (await db.execute(select(Skill.key))).scalars())
    return skills, set((await db.execute(select(HarnessProfile.key))).scalars())


def out(p: AgentProposal, skills: set[str], harnesses: set[str]) -> dict:
    """A stored proposal as work-svc gets it, checked again (see the module text). It never raises on what a
    model wrote: a profile that still cannot be rendered gives an empty `body`."""
    d = as_dict(p)
    d["profile"] = profile_of(p.profile)
    d["skills"], d["harness_key"] = skills_of(p.skills, skills)[0], harness_of(p.harness_key, harnesses)
    try:
        d["body"] = render_profile(str(p.name), d["profile"])
    except Exception as e:  # noqa: BLE001  (one bad row must not hide the others)
        log.warning("proposal %s: profile not rendered: %s", d.get("id"), type(e).__name__)
        d["body"] = ""
    return d


async def create(ctx, a: dict) -> dict:
    """Tool handler (features/tools.py) for `agents_propose`. Only the fields below are kept: whatever else the
    model sends (for example `can_propose_agents`, `model` or `effort`) is dropped. A skill that does not exist
    is refused with the list of the ones that do, so the model can send it again. Nothing is saved when a check
    fails or the profile cannot be rendered."""
    key = re.sub(r"[^a-z0-9-]+", "-", str(a.get("key", "")).lower()).strip("-")[:79]
    if not re.match(r"^[a-z][a-z0-9-]{1,78}$", key) or key in RESERVED:
        raise RpcError(-32602, "key must be kebab-case, 2-79 chars, not 'orchestrator'")
    team_ids = [str(t) for t in a.get("team_ids") or []][:20]
    for t in team_ids:  # the model must name teams by id (it gets them from context), not by key
        try:
            uuid.UUID(t)
        except ValueError:
            raise RpcError(-32602, f"team_ids must be team ids (uuid), not '{t[:40]}'") from None
    name, profile = (str(a.get("name") or "").strip() or key)[:200], profile_of(a)
    async with Session() as db:
        known_skills, known_harnesses = await _known(db)
        skills, unknown = skills_of(a.get("skills"), known_skills)
        if unknown:
            have = f"use only these: {', '.join(sorted(known_skills))}" if known_skills else "send no skills"
            raise RpcError(-32602, f"unknown skill '{unknown[0][:40]}': {have}")
        render_profile(name, profile)  # before the save: a profile that cannot be shown is never stored
        p = AgentProposal(workspace_id=uuid.UUID(ctx.workspace_id), run_id=ctx.run_id, proposed_by=ctx.agent_key,
                          key=key, name=name, description=str(a.get("description") or "")[:2000], profile=profile,
                          skills=skills, harness_key=harness_of(a.get("harness"), known_harnesses),
                          team_ids=team_ids)  # fmt: skip
        db.add(p)
        await db.commit()
        d = out(p, known_skills, known_harnesses)
    await emit(ctx.run_id, "agent.proposed", {"proposal_id": d["id"], "key": key, "name": d["name"]})
    return d


@rpc.method("agent_proposals.list")
async def proposals_list(workspace_id: str, status: str | None = "pending") -> list[dict]:
    q = select(AgentProposal).where(AgentProposal.workspace_id == uuid.UUID(workspace_id))
    if status:
        q = q.where(AgentProposal.status == status)
    async with Session() as db:
        known = await _known(db)
        rows = (await db.execute(q.order_by(AgentProposal.created_at.desc()))).scalars()
        return [out(p, *known) for p in rows]


@rpc.method("agent_proposals.get")
async def proposals_get(proposal_id: str) -> dict:
    async with Session() as db:
        p = await db.get(AgentProposal, uuid.UUID(proposal_id))
        if p is None:
            raise not_found("proposal")
        return out(p, *await _known(db))


@rpc.method("agent_proposals.decide")
async def proposals_decide(
    proposal_id: str, decision: Literal["accepted", "rejected"], by: str | None = None
) -> dict:
    async with Session() as db:
        p = await db.get(AgentProposal, uuid.UUID(proposal_id))
        if p is None:
            raise not_found("proposal")
        if p.status != "pending":
            raise RpcError(-32009, f"proposal is already {p.status}")
        p.status, p.decided_by, p.decided_at = decision, by, datetime.now(UTC)
        await db.commit()
        return out(p, *await _known(db))
