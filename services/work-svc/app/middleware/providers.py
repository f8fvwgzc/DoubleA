"""Pluggable authentication.

A provider turns credentials into a User: "local" (email + password) and "entra" (Microsoft Entra ID,
OIDC in utils/entra.py: verified ID token -> oid -> User). Then the same role picker + JWT flow runs.
"entra" is listed only when AUTH_PROVIDERS has it and the ENTRA_* settings are set.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
lazy from pwdlib import PasswordHash

from ..config import settings
from ..models import User, UserKind
lazy from ..utils import entra


@lru_cache
def hasher() -> PasswordHash:
    return PasswordHash.recommended()  # argon2


class AuthError(Exception):
    pass


class AuthProvider(Protocol):
    name: str

    async def authenticate(self, db: AsyncSession, credentials: dict) -> User: ...


class LocalPasswordProvider:
    name = "local"

    async def authenticate(self, db: AsyncSession, credentials: dict) -> User:
        email = (credentials.get("email") or "").strip().lower()
        password = credentials.get("password") or ""
        user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if not user or not user.is_active or not user.password_hash or user.kind != UserKind.human:
            hasher().hash("timing-equalizer")
            raise AuthError("invalid email or password")
        ok, new_hash = hasher().verify_and_update(password, user.password_hash)
        if not ok:
            raise AuthError("invalid email or password")
        if new_hash:
            user.password_hash = new_hash
            await db.commit()
        return user


class EntraIdProvider:
    """Microsoft Entra ID (utils/entra.py does OIDC). Takes only `entra.Verified` claims, never request JSON,
    so `POST /auth/login` cannot use it. Never creates users or roles: an admin invites people first.

    Known account: `external_id == "<tid>:<oid>"` (Microsoft's stable key; never email or UPN). First Microsoft
    sign-in: link the invited, active human user whose email equals the token's `email`, but only when Entra marks
    that email's domain as verified (optional claim `xms_edov`) and the account is not a guest.
    """

    name = "entra"

    async def authenticate(self, db: AsyncSession, credentials: dict) -> User:
        claims = credentials.get("claims")
        if not isinstance(claims, entra.Verified) or not claims.get("oid"):
            raise AuthError("Microsoft sign-in only works through the Microsoft button")
        ext = entra.external_id(claims)
        found = list((await db.execute(select(User).where(User.external_id == ext).limit(2))).scalars())
        if len(found) > 1:
            raise AuthError("this Microsoft account is linked twice; ask an admin")
        user = found[0] if found else None
        if user is None:
            email = entra.verified_email(claims)
            if email is None:
                raise AuthError(
                    "first Microsoft sign-in needs a verified email (Entra optional claim xms_edov); ask an admin"
                )
            user = (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()
            if user is None or user.external_id:
                raise AuthError("no DoubleA account for this Microsoft account; ask an admin to invite you")
            user.external_id = ext
            if not user.password_hash:
                user.auth_provider = "entra"
            await db.commit()
        if not user.is_active or user.kind != UserKind.human:
            raise AuthError("user disabled")
        return user


_ALL: dict[str, AuthProvider] = {p.name: p for p in (LocalPasswordProvider(), EntraIdProvider())}


def enabled_providers() -> list[str]:
    names = [n.strip() for n in settings().auth_providers.split(",") if n.strip() in _ALL]
    return [n for n in names if n != "entra" or entra.enabled()]


def get_provider(name: str) -> AuthProvider:
    if name not in enabled_providers():
        raise AuthError(f"auth provider '{name}' is not enabled")
    return _ALL[name]
