import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import access
from ..auth import roles as R
from ..auth.deps import Principal, current_principal, require
from ..auth.providers import hasher
from ..clients import edge, graph_sync, node
from ..db import get_db
from ..models import Role, User, Workspace, WorkspaceMember
from ..schemas import MemberIn, MemberOut, UserCreate, UserOut, WorkspaceCreate, WorkspaceOut

router = APIRouter(prefix="/api/v1", tags=["workspaces"])


# ---------- platform admin ----------
@router.get("/admin/users", tags=["admin"])
async def list_users(_: Principal = Depends(require(R.PLATFORM_MANAGE)), db: AsyncSession = Depends(get_db)) -> list[UserOut]:
    return [UserOut.model_validate(u) for u in (await db.execute(select(User).order_by(User.email))).scalars()]


@router.post("/admin/users", tags=["admin"], status_code=201)
async def create_user(body: UserCreate, _: Principal = Depends(require(R.PLATFORM_MANAGE)), db: AsyncSession = Depends(get_db)) -> UserOut:
    email = body.email.lower()
    if (await db.execute(select(User).where(User.email == email))).scalar_one_or_none():
        raise HTTPException(status.HTTP_409_CONFLICT, "email already exists")
    u = User(email=email, name=body.name, password_hash=hasher.hash(body.password), is_platform_admin=body.is_platform_admin)
    db.add(u)
    await db.commit()
    graph_sync([node("User", u.id, name=u.name, email=u.email)])
    return UserOut.model_validate(u)


@router.patch("/admin/users/{user_id}", tags=["admin"])
async def set_user_flags(
    user_id: uuid.UUID,
    is_platform_admin: bool | None = None,
    is_active: bool | None = None,
    p: Principal = Depends(require(R.PLATFORM_MANAGE)),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    u = await db.get(User, user_id)
    if not u:
        raise HTTPException(404, "user not found")
    if u.id == p.user.id and (is_platform_admin is False or is_active is False):
        raise HTTPException(400, "you cannot remove your own platform admin access")
    if is_platform_admin is not None:
        u.is_platform_admin = is_platform_admin
    if is_active is not None:
        u.is_active = is_active
    await db.commit()
    return UserOut.model_validate(u)


# ---------- workspaces ----------
@router.get("/workspaces")
async def list_workspaces(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[WorkspaceOut]:
    q = select(Workspace).order_by(Workspace.name)
    if not p.is_platform_admin:
        q = q.where(Workspace.id == p.workspace_id)
    return [WorkspaceOut.model_validate(w) for w in (await db.execute(q)).scalars()]


@router.post("/workspaces", status_code=201)
async def create_workspace(body: WorkspaceCreate, p: Principal = Depends(require(R.PLATFORM_MANAGE)), db: AsyncSession = Depends(get_db)) -> WorkspaceOut:
    owner = p.user
    if body.owner_email:
        owner = (await db.execute(select(User).where(User.email == body.owner_email.lower()))).scalar_one_or_none()
        if not owner:
            raise HTTPException(404, "owner user not found")
    if (await db.execute(select(Workspace).where(Workspace.slug == body.slug))).scalar_one_or_none():
        raise HTTPException(409, "slug already used")
    ws = Workspace(name=body.name, slug=body.slug, owner_id=owner.id)
    db.add(ws)
    await db.flush()
    db.add(WorkspaceMember(workspace_id=ws.id, user_id=owner.id, role=Role.workspace_owner))
    await db.commit()
    graph_sync(
        [node("Workspace", ws.id, name=ws.name, slug=ws.slug), node("User", owner.id, name=owner.name)],
        [edge("User", owner.id, "OWNS", "Workspace", ws.id)],
    )
    return WorkspaceOut.model_validate(ws)


@router.get("/workspaces/{ws_id}")
async def get_workspace(ws_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> WorkspaceOut:
    return WorkspaceOut.model_validate(await access.workspace(db, p, ws_id))


@router.get("/workspaces/{ws_id}/members")
async def list_members(ws_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[MemberOut]:
    await access.workspace(db, p, ws_id)
    rows = (
        await db.execute(
            select(User, WorkspaceMember.role)
            .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
            .where(WorkspaceMember.workspace_id == ws_id)
            .order_by(User.name)
        )
    ).all()
    return [MemberOut(user=UserOut.model_validate(u), role=r) for u, r in rows]


@router.put("/workspaces/{ws_id}/members")
async def upsert_member(ws_id: uuid.UUID, body: MemberIn, p: Principal = Depends(require(R.MEMBERS_MANAGE)), db: AsyncSession = Depends(get_db)) -> MemberOut:
    await access.workspace(db, p, ws_id)
    if body.role == Role.platform_admin:
        raise HTTPException(400, "platform_admin is not a workspace role")
    if body.role == Role.workspace_owner and not p.can(R.WORKSPACE_MANAGE):
        raise HTTPException(403, "only an owner can add another owner")
    email = body.email.strip().lower()
    u = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
    if not u:
        if not body.password:
            raise HTTPException(422, "new user: give name and password")
        u = User(email=email, name=body.name or email.split("@")[0], password_hash=hasher.hash(body.password))
        db.add(u)
        await db.flush()
    m = (
        await db.execute(select(WorkspaceMember).where(WorkspaceMember.workspace_id == ws_id, WorkspaceMember.user_id == u.id))
    ).scalar_one_or_none()
    if m:
        m.role = body.role
    else:
        db.add(WorkspaceMember(workspace_id=ws_id, user_id=u.id, role=body.role))
    await db.commit()
    graph_sync([node("User", u.id, name=u.name)], [edge("User", u.id, "MEMBER_OF", "Workspace", ws_id)])
    return MemberOut(user=UserOut.model_validate(u), role=body.role)
