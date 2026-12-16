"""Pluggable authentication.

A provider turns credentials into a User. Today: "local" (email + password, JWT issued by
work-svc). Later: "entra" (Microsoft Entra ID / OIDC): verify the ID token, map oid -> User,
then the same role picker + JWT flow runs. Nothing else in the app changes.
"""
from __future__ import annotations

from typing import Protocol

from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..models import User

hasher = PasswordHash.recommended()  # argon2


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
        if not user or not user.is_active or not user.password_hash:
            hasher.hash("timing-equalizer")
            raise AuthError("invalid email or password")
        ok, new_hash = hasher.verify_and_update(password, user.password_hash)
        if not ok:
            raise AuthError("invalid email or password")
        if new_hash:
            user.password_hash = new_hash
            await db.commit()
        return user


class EntraIdProvider:
    """Placeholder. Needs tenant id, client id and JWKS validation of the ID token."""

    name = "entra"

    async def authenticate(self, db: AsyncSession, credentials: dict) -> User:
        raise AuthError("Entra ID sign-in is not configured yet")


_ALL: dict[str, AuthProvider] = {p.name: p for p in (LocalPasswordProvider(), EntraIdProvider())}


def enabled_providers() -> list[str]:
    return [n.strip() for n in settings().auth_providers.split(",") if n.strip() in _ALL]


def get_provider(name: str) -> AuthProvider:
    if name not in enabled_providers():
        raise AuthError(f"auth provider '{name}' is not enabled")
    return _ALL[name]
