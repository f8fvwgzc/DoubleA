"""Table access for the OCE sync (R90): oce.occ_namespaces, oce.occ_agents and the few registry reads and writes
the sync needs (oce.agents). Rows go in and out as plain dicts.

The only SQL of the OCE sync lives here, so utils/occ_sync.py and utils/occ_agents.py stay testable with the
in-memory tests/fake_store.py. Writes change the given fields only, so two writers never undo each other's other
fields. A write never makes a half row: `save_*` updates first and inserts only when every NOT NULL column is
given; `update_agent` never inserts (a state write on a row that a sync removed meanwhile does nothing).
"""

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from ..db import Session
from ..models.control import Space
from ..models.occ import OccAgent, OccNamespace
from ..models.registry import Agent

NS_FIELDS = ("ws_key", "namespace_id", "credential_source_id", "key_fp", "updated_at")
AGENT_FIELDS = ("id", "ws_key", "agent_key", "model", "effort", "configuration_id", "conf_fp", "agent_id",
                "deployed_revision_id", "deployed_fp", "state", "error", "deploy_requested_at",
                "last_used_at")  # fmt: skip
# NOT NULL columns a new occ_agents row must bring
NEW_AGENT = ("configuration_id", "conf_fp", "model", "effort")


def _ns(row: OccNamespace) -> dict:
    return {f: getattr(row, f) for f in NS_FIELDS}


def _agent(row: OccAgent) -> dict:
    return {f: getattr(row, f) for f in AGENT_FIELDS}


# ---- oce.occ_namespaces ----
async def get_ns(ws_key: str) -> dict | None:
    async with Session() as db:
        row = await db.get(OccNamespace, ws_key)
        return _ns(row) if row else None


async def save_ns(ws_key: str, **fields: Any) -> dict:
    """Update the workspace's row, or insert it (a new row needs `namespace_id`). Update first: Postgres checks
    NOT NULL on the row an upsert would insert before it looks for the conflict, so a partial upsert fails."""
    async with Session() as db:
        upd = update(OccNamespace).where(OccNamespace.ws_key == ws_key)
        row = (
            await db.scalars(upd.values(**fields, updated_at=func.now()).returning(OccNamespace))
        ).one_or_none()
        if row is None:
            if not fields.get("namespace_id"):
                raise ValueError("a new occ_namespaces row needs namespace_id")
            stmt = insert(OccNamespace).values(ws_key=ws_key, **fields)
            stmt = stmt.on_conflict_do_update(
                index_elements=["ws_key"], set_={**fields, "updated_at": func.now()}
            )
            row = (await db.scalars(stmt.returning(OccNamespace))).one()
        await db.commit()
        return _ns(row)


async def delete_ns(ws_key: str) -> None:
    async with Session() as db:
        await db.execute(delete(OccNamespace).where(OccNamespace.ws_key == ws_key))
        await db.commit()


async def all_ws_keys() -> list[str]:
    async with Session() as db:
        return list((await db.scalars(select(OccNamespace.ws_key))).all())


# ---- oce.occ_agents ----
async def list_agents(ws_key: str | None = None) -> list[dict]:
    """One workspace's Agents, or every workspace's (None)."""
    q = select(OccAgent).order_by(OccAgent.ws_key, OccAgent.agent_key)
    if ws_key is not None:
        q = q.where(OccAgent.ws_key == ws_key)
    async with Session() as db:
        return [_agent(r) for r in (await db.scalars(q)).all()]


async def get_agent(ws_key: str, agent_key: str) -> dict | None:
    q = select(OccAgent).where(OccAgent.ws_key == ws_key, OccAgent.agent_key == agent_key)
    async with Session() as db:
        row = (await db.scalars(q)).one_or_none()
        return _agent(row) if row else None


async def find_agent(agent_id: str) -> dict | None:
    async with Session() as db:
        row = (await db.scalars(select(OccAgent).where(OccAgent.agent_id == agent_id))).one_or_none()
        return _agent(row) if row else None


async def save_agent(ws_key: str, agent_key: str, **fields: Any) -> dict:
    """Update one agent's row by (ws_key, agent_key), or insert it. A new row needs configuration_id, conf_fp,
    model and effort (ValueError otherwise: nothing is written). For state writes use `update_agent`."""
    if not fields:
        row = await get_agent(ws_key, agent_key)
        if row is None:
            raise LookupError("no such agent row")
        return row
    async with Session() as db:  # update first, for the same reason as save_ns
        upd = update(OccAgent).where(OccAgent.ws_key == ws_key, OccAgent.agent_key == agent_key)
        row = (await db.scalars(upd.values(**fields).returning(OccAgent))).one_or_none()
        if row is None:
            missing = [f for f in NEW_AGENT if fields.get(f) is None]
            if missing:
                raise ValueError(f"a new occ_agents row needs {', '.join(missing)}")
            stmt = insert(OccAgent).values(ws_key=ws_key, agent_key=agent_key, **fields)
            stmt = stmt.on_conflict_do_update(index_elements=["ws_key", "agent_key"], set_=fields)
            row = (await db.scalars(stmt.returning(OccAgent))).one()
        await db.commit()
        return _agent(row)


async def update_agent(row_id: Any, **fields: Any) -> dict | None:
    """Change fields of the row with this id. None when the row is gone (removed by a sync): nothing is made."""
    async with Session() as db:
        upd = update(OccAgent).where(OccAgent.id == row_id).values(**fields).returning(OccAgent)
        row = (await db.scalars(upd)).one_or_none()
        await db.commit()
        return _agent(row) if row else None


async def update_agent_if(row_id: Any, seen: dict, **fields: Any) -> dict | None:
    """`update_agent`, but only while the row still holds the `seen` values (one statement, so a writer that read
    the row a moment ago never undoes what another process wrote meanwhile). None: the row is gone or changed.
    """
    async with Session() as db:
        upd = update(OccAgent).where(OccAgent.id == row_id)
        for name, value in seen.items():
            col = getattr(OccAgent, name)
            upd = upd.where(col.is_(None) if value is None else col == value)
        row = (await db.scalars(upd.values(**fields).returning(OccAgent))).one_or_none()
        await db.commit()
        return _agent(row) if row else None


async def touch(agent_id: str) -> None:
    """A run on this Agent ended now (the idle loop and the LRU stop go by it)."""
    async with Session() as db:
        await db.execute(
            update(OccAgent).where(OccAgent.agent_id == agent_id).values(last_used_at=datetime.now(UTC))
        )
        await db.commit()


async def delete_agent(row_id: Any) -> None:
    async with Session() as db:
        await db.execute(delete(OccAgent).where(OccAgent.id == row_id))
        await db.commit()


# ---- the registry (oce.agents), as far as the sync needs it ----
async def registry_agents(ws_key: str) -> list[dict]:
    """The active agents of this workspace, by key: what OCE should hold → {key, name, description, model,
    effort} (model / effort None: the workspace default)."""
    q = (
        select(Agent)
        .where(Agent.workspace_id == uuid.UUID(ws_key), Agent.status == "active")
        .order_by(Agent.key)
    )
    async with Session() as db:
        return [{"key": a.key, "name": a.name, "description": a.description or "", "model": a.model,
                 "effort": a.effort} for a in (await db.scalars(q)).all()]  # fmt: skip


def registry_query():
    """Every registry agent with its age in seconds. Postgres writes `updated_at` (its `now()`), so Postgres also
    says how old it is: the clock of the oce-svc host may differ from the database's."""
    return select(Agent, func.extract("epoch", func.now() - Agent.updated_at)).order_by(Agent.key)


async def registry_rows() -> list[dict]:
    """Every registry agent → {key, workspace_id (str or None), status, updated_at, age_s (seconds since
    `updated_at` by the database clock; None: never written)}."""
    async with Session() as db:
        rows = (await db.execute(registry_query())).all()
        return [{"key": a.key, "workspace_id": str(a.workspace_id) if a.workspace_id else None,
                 "status": a.status, "updated_at": a.updated_at,
                 "age_s": float(age) if age is not None else None} for a, age in rows]  # fmt: skip


async def set_registry(key: str, *, status: str | None = None, workspace_id: str | None = None) -> None:
    """Set an agent's status and/or home workspace (the reconcile's `align`); other fields stay."""
    fields: dict = {}
    if status is not None:
        fields["status"] = status
    if workspace_id is not None:
        fields["workspace_id"] = uuid.UUID(workspace_id)
    if not fields:
        return
    async with Session() as db:
        await db.execute(update(Agent).where(Agent.key == key).values(**fields))
        await db.commit()


async def agent_workspaces() -> list[str]:
    """The workspaces that have an active registry agent."""
    q = select(Agent.workspace_id).where(Agent.status == "active", Agent.workspace_id.is_not(None)).distinct()
    async with Session() as db:
        return sorted(str(w) for w in (await db.scalars(q)).all())


async def managed_workspaces() -> list[str]:
    """The control namespaces (R91): work-svc knows nothing of them, so it never decides about their agents."""
    async with Session() as db:
        return sorted(
            str(i) for i in (await db.scalars(select(Space.id).where(Space.status == "active"))).all()
        )
