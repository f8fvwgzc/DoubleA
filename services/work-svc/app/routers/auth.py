"""Login with role picker.

1. POST /auth/login  -> if the user has one role: token. If many (for example platform_admin
   AND workspace_owner): `needs_role_selection` + a 5-minute selection token + the options.
2. POST /auth/select-role -> token for the chosen role (and workspace).
The active role is inside the JWT. To switch role, log in again (or call switch-role).
"""
import time
import uuid

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import roles as R
from ..auth import tokens
from ..auth.deps import Principal, current_principal
from ..auth.providers import AuthError, enabled_providers, get_provider
from ..db import get_db
from ..models import Role, User, Workspace, WorkspaceMember
from ..redis import redis
from ..schemas import LoginIn, LoginOut, MeOut, RoleOption, SelectRoleIn, TokenOut, UserOut

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

ROLE_LABEL = {
    Role.platform_admin: "Platform admin",
    Role.workspace_owner: "Workspace owner",
    Role.workspace_admin: "Workspace admin",
    Role.member: "Member",
    Role.guest: "Guest",
}


async def role_options(db: AsyncSession, user: User) -> list[RoleOption]:
    opts: list[RoleOption] = []
    if user.is_platform_admin:
        opts.append(RoleOption(role=Role.platform_admin, label="Platform admin (all workspaces)"))
    rows = (
        await db.execute(
            select(WorkspaceMember.role, Workspace.id, Workspace.name)
            .join(Workspace, Workspace.id == WorkspaceMember.workspace_id)
            .where(WorkspaceMember.user_id == user.id)
        )
    ).all()
    for role, ws_id, ws_name in rows:
        opts.append(RoleOption(role=role, workspace_id=ws_id, workspace_name=ws_name, label=f"{ROLE_LABEL[role]} · {ws_name}"))
    opts.sort(key=lambda o: -R.RANK[o.role])
    return opts


def _issue(user: User, opt: RoleOption) -> TokenOut:
    tok, exp = tokens.access_token(user.id, opt.role.value, opt.workspace_id)
    return TokenOut(access_token=tok, expires_at=exp, role=opt.role, workspace_id=opt.workspace_id)


@router.get("/providers")
async def providers() -> list[str]:
    return enabled_providers()


@router.post("/login")
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)) -> LoginOut:
    try:
        user = await get_provider(body.provider).authenticate(db, body.model_dump())
    except AuthError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(e)) from e
    opts = await role_options(db, user)
    if not opts:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "no role granted; ask an admin to add you to a workspace")
    if len(opts) == 1:
        return LoginOut(needs_role_selection=False, token=_issue(user, opts[0]), roles=opts)
    return LoginOut(needs_role_selection=True, selection_token=tokens.selection_token(user.id), roles=opts)


@router.post("/select-role")
async def select_role(body: SelectRoleIn, db: AsyncSession = Depends(get_db)) -> TokenOut:
    try:
        claims = tokens.decode(body.selection_token, "role_selection")
    except jwt.PyJWTError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "selection expired, log in again") from e
    # one-time use
    if not await redis().set(f"used:{claims['jti']}", "1", nx=True, ex=600):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "selection already used, log in again")
    user = await db.get(User, uuid.UUID(claims["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "user disabled")
    for opt in await role_options(db, user):
        if opt.role == body.role and opt.workspace_id == body.workspace_id:
            return _issue(user, opt)
    raise HTTPException(status.HTTP_403_FORBIDDEN, "role not granted")


@router.post("/switch-role")
async def switch_role(body: RoleOption, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> TokenOut:
    for opt in await role_options(db, p.user):
        if opt.role == body.role and opt.workspace_id == body.workspace_id:
            await _revoke(p)
            return _issue(p.user, opt)
    raise HTTPException(status.HTTP_403_FORBIDDEN, "role not granted")


@router.get("/me")
async def me(p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> MeOut:
    return MeOut(
        user=UserOut.model_validate(p.user),
        role=p.role,
        workspace_id=p.workspace_id,
        permissions=sorted(R.PERMISSIONS[p.role]),
        available_roles=await role_options(db, p.user),
    )


async def _revoke(p: Principal) -> None:
    ttl = max(1, int(p.exp - time.time()))
    await redis().set(f"revoked:{p.jti}", "1", ex=ttl)


@router.post("/logout", status_code=204)
async def logout(p: Principal = Depends(current_principal)) -> None:
    await _revoke(p)
