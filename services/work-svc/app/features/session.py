"""Login with role picker (specs/auth.md).

1. POST /auth/login -> one role: token. Several (e.g. platform_admin + workspace_admin): a 5-minute
   one-time selection token + the options.
2. POST /auth/select-role -> token for the chosen role (+ workspace).
3. POST /auth/switch-role -> new token without logging out.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
lazy import jwt

from ..db import get_db
from ..middleware import authz, tokens
from ..middleware.principal import Principal, current
from ..middleware.providers import AuthError, enabled_providers, get_provider
from ..middleware.token import revoke
from ..models import Project, ProjectMember, Role, Team, TeamMember, User, Workspace, WorkspaceMember
from ..schemas import (
    LoginIn,
    LoginOut,
    MeOut,
    ProjectRoleOut,
    RoleOption,
    SelectRoleIn,
    TeamRoleOut,
    TokenOut,
    UserOut,
)
from ..utils.redis import redis

router = APIRouter(prefix="/api/v1/auth", tags=["session"])

ROLE_LABEL = {
    Role.platform_admin: "Platform admin",
    Role.workspace_admin: "Workspace admin",
    Role.member: "Member",
    Role.guest: "Guest",
}
RANK = {Role.platform_admin: 100, Role.workspace_admin: 80, Role.member: 40, Role.guest: 10}


async def role_options(db: AsyncSession, user: User) -> list[RoleOption]:
    opts: list[RoleOption] = []
    if user.is_platform_admin:
        opts.append(RoleOption(role=Role.platform_admin, label="Platform admin · console"))
    rows = await db.execute(
        select(WorkspaceMember.role, Workspace.id, Workspace.name)
        .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
        .where(WorkspaceMember.user_id == user.id)
    )
    for role, ws_id, ws_name in rows:
        label = f"{ROLE_LABEL[role]} · {ws_name}"
        opts.append(RoleOption(role=role, workspace_id=ws_id, workspace_name=ws_name, label=label))
    opts.sort(key=lambda o: -RANK[o.role])
    return opts


def _issue(user: User, opt: RoleOption) -> TokenOut:
    tok, exp = tokens.access_token(user.id, opt.role.value, opt.workspace_id)
    return TokenOut(access_token=tok, expires_at=exp, role=opt.role, workspace_id=opt.workspace_id)


def _match(opts: list[RoleOption], role: Role, ws: uuid.UUID | None) -> RoleOption:
    for opt in opts:
        if opt.role == role and opt.workspace_id == ws:
            return opt
    raise HTTPException(status.HTTP_403_FORBIDDEN, "role not granted")


@router.get("/providers")
async def providers() -> list[str]:
    return enabled_providers()


@router.post("/login")
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)) -> LoginOut:
    try:
        user = await get_provider(body.provider).authenticate(db, body.model_dump())
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from e
    return await login_out(db, user)


async def login_out(db: AsyncSession, user: User) -> LoginOut:
    """After any provider: one role -> token; several -> one-time role picker (also used by entra_login)."""
    opts = await role_options(db, user)
    if not opts:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no role granted; ask an admin to invite you")
    if len(opts) == 1:
        return LoginOut(needs_role_selection=False, token=_issue(user, opts[0]), roles=opts)
    sel = tokens.selection_token(user.id)
    return LoginOut(needs_role_selection=True, selection_token=sel, roles=opts)


@router.post("/select-role")
async def select_role(body: SelectRoleIn, db: AsyncSession = Depends(get_db)) -> TokenOut:
    try:
        claims = tokens.decode(body.selection_token, "role_selection")
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "selection expired, log in again") from e
    if not await redis().set(f"used:{claims['jti']}", "1", nx=True, ex=600):  # one-time use
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "selection already used, log in again")
    user = await db.get(User, uuid.UUID(claims["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user disabled")
    return _issue(user, _match(await role_options(db, user), body.role, body.workspace_id))


@router.post("/switch-role")
async def switch_role(
    body: RoleOption, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TokenOut:
    user = await db.get(User, p.user_id)
    opt = _match(await role_options(db, user), body.role, body.workspace_id)
    await revoke(p)
    return _issue(user, opt)


@router.get("/me")
async def me(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> MeOut:
    user = await db.get(User, p.user_id)
    teams, projects = [], []
    if p.workspace_id:
        rows = await db.execute(
            select(TeamMember.team_id, TeamMember.role)
            .join(Team, Team.id == TeamMember.team_id)
            .where(TeamMember.user_id == p.user_id, Team.workspace_id == p.workspace_id)
        )
        teams = [TeamRoleOut(team_id=t, role=r) for t, r in rows]
        rows = await db.execute(
            select(ProjectMember.project_id, ProjectMember.role)
            .join(Project, Project.id == ProjectMember.project_id)
            .join(Team, Team.id == Project.team_id)
            .where(ProjectMember.user_id == p.user_id, Team.workspace_id == p.workspace_id)
        )
        projects = [ProjectRoleOut(project_id=x, role=r) for x, r in rows]
    return MeOut(
        user=UserOut.model_validate(user),
        role=p.role,
        workspace_id=p.workspace_id,
        permissions=await authz.permissions(db, p),
        teams=teams,
        projects=projects,
        available_roles=await role_options(db, user),
    )


@router.post("/logout", status_code=204)
async def logout(p: Principal = Depends(current)) -> None:
    await revoke(p)
