"""The active workspace: details, members (invite), labels."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..middleware.providers import hasher
from ..models import Label, Role, User, UserKind, WorkspaceMember
from ..schemas import LabelIn, LabelOut, MemberIn, MemberOut, UserOut, WorkspaceOut
from ..utils import access
from ..utils.errors import conflict, invalid

AGENT_EMAIL_DOMAIN = "@agents.doublea.local"  # agents.py names agent users <key>@agents.doublea.local

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


@router.get("/{ws_id}")
async def get_workspace(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> WorkspaceOut:
    ws = await access.workspace(db, p, ws_id)
    await authz.check(db, p, "workspace.read", authz.workspace(ws.id))
    return WorkspaceOut.model_validate(ws)


@router.get("/{ws_id}/members")
async def list_members(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[MemberOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    rows = await db.execute(
        select(User, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == ws_id)
        .order_by(User.name)
    )
    return [MemberOut(user=UserOut.model_validate(u), role=r) for u, r in rows]


@router.put("/{ws_id}/members")
async def invite_member(
    ws_id: uuid.UUID, body: MemberIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> MemberOut:
    """Invite someone into the workspace as workspace_admin, member or guest."""
    await authz.check(db, p, "member.manage", authz.workspace(ws_id))
    if body.role == Role.platform_admin:
        raise HTTPException(400, "platform_admin is not a workspace role")
    email = body.email.strip().lower()
    u = await db.scalar(select(User).where(User.email == email))
    # Agents join only through the agents routes: their first membership is their home workspace (agents.at_home),
    # and their address is reserved, so nobody can hold an agent's (or the orchestrator's) email first.
    if u is not None and u.kind == UserKind.agent:
        raise conflict("agents join a workspace only from the agents page, not as invited members")
    if u is None and email.endswith(AGENT_EMAIL_DOMAIN):
        raise invalid(f"addresses on {AGENT_EMAIL_DOMAIN[1:]} are reserved for agents")
    if not u:
        if not body.password:
            raise invalid("new user: give name and password")
        u = User(
            email=email, name=body.name or email.split("@")[0], password_hash=hasher().hash(body.password)
        )
        db.add(u)
        await db.flush()
    m = await db.scalar(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws_id, WorkspaceMember.user_id == u.id)
    )
    if m:
        m.role = body.role
    else:
        db.add(WorkspaceMember(workspace_id=ws_id, user_id=u.id, role=body.role))
    out = MemberOut(user=UserOut.model_validate(u), role=body.role)
    await events.commit(
        db,
        p,
        ws_id=ws_id,
        entity="member",
        entity_id=u.id,
        action="updated",
        changes={"role": body.role},
        data=out,
    )
    return out


@router.get("/{ws_id}/labels", tags=["labels"])
async def list_labels(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[LabelOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    rows = (await db.execute(select(Label).where(Label.workspace_id == ws_id).order_by(Label.name))).scalars()
    return [LabelOut.model_validate(x) for x in rows]


@router.post("/{ws_id}/labels", tags=["labels"], status_code=201)
async def create_label(
    ws_id: uuid.UUID, body: LabelIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> LabelOut:
    await authz.check(db, p, "label.create", authz.workspace(ws_id))
    if body.team_id:
        await access.team(db, p, body.team_id)
    lb = Label(workspace_id=ws_id, **body.model_dump())
    db.add(lb)
    await db.flush()
    out = LabelOut.model_validate(lb)
    await events.commit(db, p, ws_id=ws_id, entity="label", entity_id=lb.id, action="created", data=out)
    return out
