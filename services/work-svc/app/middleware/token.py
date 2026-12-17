"""ASGI middleware: validate the bearer token on every request (R9).

Public paths skip it. WebSocket connections authenticate with their first frame (features/realtime).
"""

import time
import uuid

from fastapi import HTTPException
from sqlalchemy import select
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
lazy import jwt

from ..db import SessionLocal
from ..models import Role, User, WorkspaceMember
from ..utils.errors import unauthorized
from ..utils.redis import redis
from . import tokens
from .principal import Principal

PUBLIC = {
    "/healthz",
    "/docs",
    "/docs/oauth2-redirect",
    "/openapi.json",
    "/api/v1/config",
    "/api/v1/auth/login",
    "/api/v1/auth/select-role",
    "/api/v1/auth/providers",
    "/api/v1/auth/entra/start",  # Microsoft sign-in redirects (R60)
    "/api/v1/auth/entra/callback",
    "/api/v1/auth/entra/redeem",  # ticket + this browser's cookie, once (features/entra_login.py)
    "/rpc",  # service-to-service JSON-RPC; never routed by the ingress
    "/rpc/methods",
}


async def authenticate(raw: str) -> Principal:
    """Bearer token -> Principal. Raises 401. Used by the middleware and by the WebSocket handshake."""
    token = raw.removeprefix("Bearer ").strip()
    if not token:
        raise unauthorized()
    try:
        claims = tokens.decode(token, "access")
    except jwt.PyJWTError as e:
        raise unauthorized(f"invalid token: {e}") from e
    if await redis().exists(f"revoked:{claims['jti']}"):
        raise unauthorized("token revoked")
    role = Role(claims["role"])
    ws = uuid.UUID(claims["ws"]) if claims.get("ws") else None
    async with SessionLocal() as db:
        user = await db.get(User, uuid.UUID(claims["sub"]))
        if user is None or not user.is_active:
            raise unauthorized("user disabled")
        if role == Role.platform_admin and not user.is_platform_admin:
            raise unauthorized("role no longer granted")
        if ws is not None:
            granted = await db.scalar(
                select(WorkspaceMember.role).where(
                    WorkspaceMember.workspace_id == ws, WorkspaceMember.user_id == user.id
                )
            )
            if granted != role:
                raise unauthorized("role no longer granted")
    return Principal(
        user_id=user.id,
        email=user.email,
        name=user.name,
        is_platform_admin=user.is_platform_admin,
        role=role,
        workspace_id=ws,
        jti=claims["jti"],
        exp=claims["exp"],
        kind=user.kind,
    )


class TokenMiddleware:
    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope["path"] in PUBLIC or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return
        try:
            principal = await authenticate(Headers(scope=scope).get("authorization", ""))
        except HTTPException as e:
            resp = JSONResponse({"detail": e.detail}, e.status_code, headers=e.headers)
            await resp(scope, receive, send)
            return
        scope.setdefault("state", {})["principal"] = principal
        await self.app(scope, receive, send)


async def revoke(p: Principal) -> None:
    await redis().set(f"revoked:{p.jti}", "1", ex=max(1, int(p.exp - time.time())))
