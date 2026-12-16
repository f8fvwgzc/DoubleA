"""Authentication + authorization middleware (FastAPI dependencies)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db
from ..models import Role, User
from ..redis import redis
from . import roles, tokens

bearer = HTTPBearer(auto_error=False)


@dataclass
class Principal:
    user: User
    role: Role
    workspace_id: uuid.UUID | None
    jti: str
    exp: int

    @property
    def is_platform_admin(self) -> bool:
        return self.role == Role.platform_admin

    def can(self, perm: str) -> bool:
        return roles.has(self.role, perm)


def _401(msg: str = "not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, msg, headers={"WWW-Authenticate": "Bearer"})


async def current_principal(
    cred: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> Principal:
    if cred is None:
        raise _401()
    try:
        claims = tokens.decode(cred.credentials, "access")
    except jwt.PyJWTError as e:
        raise _401(f"invalid token: {e}") from e
    if await redis().exists(f"revoked:{claims['jti']}"):
        raise _401("token revoked")
    user = await db.get(User, uuid.UUID(claims["sub"]))
    if user is None or not user.is_active:
        raise _401("user disabled")
    role = Role(claims["role"])
    if role == Role.platform_admin and not user.is_platform_admin:
        raise _401("role no longer granted")
    ws = uuid.UUID(claims["ws"]) if claims.get("ws") else None
    return Principal(user=user, role=role, workspace_id=ws, jti=claims["jti"], exp=claims["exp"])


def require(perm: str):
    async def dep(p: Principal = Depends(current_principal)) -> Principal:
        if not p.can(perm):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"role '{p.role.value}' lacks permission '{perm}'")
        return p

    return dep


def check_workspace(p: Principal, workspace_id: uuid.UUID) -> None:
    """A workspace-scoped role only sees its own workspace. Platform admin sees all."""
    if p.is_platform_admin:
        return
    if p.workspace_id != workspace_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not found")


async def agentic_enabled() -> None:
    if settings().non_agentic:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")
