"""Platform console (platform_admin): users and workspaces."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..middleware.providers import hasher
from ..models import Role, User, Workspace, WorkspaceMember
from ..schemas import MemberOut, UserCreate, UserOut, WorkspaceCreate, WorkspaceOut
from ..utils.errors import conflict, not_found

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


async def _console(db: AsyncSession, p: Principal, action: str = "platform.manage") -> None:
    await authz.check(db, p, action, authz.platform())


@router.get("/users")
async def list_users(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> list[UserOut]:
    await _console(db, p)
    return [
        UserOut.model_validate(u) for u in (await db.execute(select(User).order_by(User.email))).scalars()
    ]


@router.post("/users", status_code=201)
async def create_user(
    body: UserCreate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> UserOut:
    await _console(db, p)
    email = body.email.lower()
    if await db.scalar(select(User.id).where(User.email == email)):
        raise conflict("email already exists")
    u = User(
        email=email,
        name=body.name,
        password_hash=hasher().hash(body.password),
        is_platform_admin=body.is_platform_admin,
    )
    db.add(u)
    await db.commit()  # no workspace yet: the graph sees the user when they join one
    return UserOut.model_validate(u)


@router.patch("/users/{user_id}")
async def set_user_flags(
    user_id: uuid.UUID,
    is_platform_admin: bool | None = None,
    is_active: bool | None = None,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    await _console(db, p)
    u = await db.get(User, user_id)
    if not u:
        raise not_found("user")
    if u.id == p.user_id and (is_platform_admin is False or is_active is False):
        raise HTTPException(400, "you cannot remove your own platform admin access")
    if is_platform_admin is not None:
        u.is_platform_admin = is_platform_admin
    if is_active is not None:
        u.is_active = is_active
    await db.commit()
    return UserOut.model_validate(u)


@router.get("/workspaces")
async def list_workspaces(
    p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[WorkspaceOut]:
    await _console(db, p, "workspace.list")
    rows = (await db.execute(select(Workspace).order_by(Workspace.name))).scalars()
    return [WorkspaceOut.model_validate(w) for w in rows]


@router.post("/workspaces", status_code=201)
async def create_workspace(
    body: WorkspaceCreate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> WorkspaceOut:
    """Only platform_admin creates workspaces (R11). The chosen user becomes workspace_admin."""
    await _console(db, p, "workspace.create")
    admin = await db.get(User, p.user_id)
    if body.admin_email:
        admin = await db.scalar(select(User).where(User.email == body.admin_email.lower()))
        if not admin:
            raise not_found("admin user")
    if await db.scalar(select(Workspace.id).where(Workspace.slug == body.slug)):
        raise conflict("slug already used")
    ws = Workspace(name=body.name, slug=body.slug, owner_id=admin.id)
    db.add(ws)
    await db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=admin.id, role=Role.workspace_admin))
    out = WorkspaceOut.model_validate(ws)
    await events.commit(db, p, ws_id=ws.id, entity="workspace", entity_id=ws.id, action="created", data=out)
    member = MemberOut(user=UserOut.model_validate(admin), role=Role.workspace_admin)
    await events.commit(db, p, ws_id=ws.id, entity="member", entity_id=admin.id, action="updated",
                        changes={"role": Role.workspace_admin.value}, data=member)  # fmt: skip
    return out
