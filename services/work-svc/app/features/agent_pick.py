"""Which agent runs when the caller names none (R89).

A workspace starts with no agents: admins and team owners create each one with "+ New agent". So no route may
assume a key such as `planner` or `coder`. A route takes the key the caller gives, or asks `pick` for the
workspace's first agent that fits the job, or answers 409 "create an agent first".

Fit (oce-svc `runs.start` holds the real rules; this only chooses a sensible default):
- code: an agent on a Codex harness (`runner: codex`) first, else the oldest active agent (a code run uses the
  code harness whatever the agent's own harness is).
- chat, propose: a Codex agent is never the default (oce-svc would run it on chat-safe / plan-safe, and a caller
  may still name one). Propose likes a harness with `output: json`, chat one with `output: text`; else the oldest
  agent that fits.

- design (R32, R90): the oldest active agent an admin ticked "May design new agents" on (the registry flag
  `can_propose_agents`) that can chat. None: 409 with one fixed text, whatever the reason.

A chat or Codex thread whose saved agent was disabled or removed asks `usable` and picks again.
"""

import uuid
from typing import Literal

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, UserKind, WorkspaceMember
from . import agents

Purpose = Literal["chat", "propose", "code", "design"]
WHERE = "in Organization settings → Agents"
NO_AGENT = f"No agent yet: create one {WHERE}"
ALL_OFF = f"Every agent is disabled: enable one or create one {WHERE}"
NO_FIT = "No agent can {what} yet: create one with a chat or plan harness " + WHERE
NO_DESIGNER = "No agent may design agents yet: tick 'May design new agents' on an agent"
WHAT = {"chat": "chat", "propose": "propose tasks"}  # a code run never ends here: any agent can run code
LIKES = {"chat": "text", "propose": "json"}  # the harness output each job prefers


async def pick(db: AsyncSession, ws_id: uuid.UUID, purpose: Purpose, key: str | None = None) -> str:
    """The agent key for this job. A given key is returned as it is: the caller's `agents.find` still answers 404
    for a wrong one, and oce-svc is not asked. Without a key: the first agent of this workspace that fits."""
    if key:
        return key
    mine = await _active_agents(db, ws_id)
    if not mine and purpose == "design":
        raise HTTPException(409, NO_DESIGNER)
    if not mine:
        raise HTTPException(409, ALL_OFF if await _active_agents(db, ws_id, active=False) else NO_AGENT)
    rows = await agents.oce("agents.list", {"workspace_id": str(ws_id)})
    registry = {a["key"]: a for a in rows or []}
    harness = {h["key"]: h for h in await agents.oce("harness.list", {}) or []}
    found = []  # (key, harness, registry row), oldest first: only agents oce-svc knows and has not disabled
    for k in mine:
        a = registry.get(k)
        if a is not None and a.get("status", "active") == "active":
            found.append((k, harness.get(a.get("harness_key")) or {}, a))
    if purpose == "design":  # only an agent an admin marked, and one that can chat (not a Codex agent)
        marked = [k for k, h, a in found if a.get("can_propose_agents") and h.get("runner") != "codex"]
        if not marked:
            raise HTTPException(409, NO_DESIGNER)
        return marked[0]
    if not found:
        raise HTTPException(409, NO_AGENT)
    if purpose == "code":
        return next((k for k, h, _ in found if h.get("runner") == "codex"), found[0][0])
    fits = [(k, h) for k, h, _ in found if h.get("runner") != "codex"]
    if not fits:
        raise HTTPException(409, NO_FIT.format(what=WHAT[purpose]))
    return next((k for k, h in fits if h.get("output") == LIKES[purpose]), fits[0][0])


async def usable(db: AsyncSession, ws_id: uuid.UUID, key: str | None) -> bool:
    """This key is an active agent at home in this workspace (not disabled, not removed)."""
    return bool(key) and key in await _active_agents(db, ws_id)


async def _active_agents(db: AsyncSession, ws_id: uuid.UUID, active: bool = True) -> list[str]:
    """Keys of the active (or, with `active=False`, the disabled) agents at home in this workspace, oldest first.
    The reserved orchestrator (R32) is at home everywhere, so it is never a default."""
    rows = await db.execute(
        select(User)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(
            WorkspaceMember.workspace_id == ws_id,
            User.kind == UserKind.agent,
            User.is_active.is_(active),
            User.agent_key.is_not(None),
            User.agent_key != agents.ORCHESTRATOR,
        )
        .order_by(User.created_at, User.id)
    )
    return [u.agent_key for u in rows.scalars() if await agents.at_home(db, u, ws_id)]
