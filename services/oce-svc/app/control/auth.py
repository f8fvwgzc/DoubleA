"""Who calls `/v1` and what they may do (docs/OCE-API.md#authentication).

A client sends its key as `x-api-key: <key>` (or `Authorization: Bearer <key>`). OCE_ADMIN_KEY is the installation's
own client; the others are rows of `oce.api_clients`, which keep only the sha256 of their key. Scopes: `read`, `run`
(ask agents, start and steer tasks), `configure` (namespaces' contents), `admin` (everything, all namespaces). A
client limited to some namespaces gets 404 for any other, the same as for one that does not exist.
"""

import hmac
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from doublea_common import non_agentic
from fastapi import Depends, Path, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import select

from ..config import settings
from ..db import Session
from ..models import ApiClient, Space
from ..utils import spaces
from ..utils.crypto import digest
from .errors import ApiError, not_found

SCOPES = ("read", "run", "configure", "admin")
KEY_PREFIX = "dok_"  # easy to find for a secret scanner
MIN_KEY = 32


@dataclass(frozen=True)
class Caller:
    name: str
    scopes: frozenset[str] = field(default_factory=frozenset)
    namespaces: tuple[str, ...] | None = None  # None: all

    def may(self, scope: str) -> bool:
        return "admin" in self.scopes or scope in self.scopes or scope == "read"

    def sees(self, space_key: str) -> bool:
        return "admin" in self.scopes or self.namespaces is None or space_key in self.namespaces


ROOT = Caller("admin", frozenset({"admin"}))


def new_key() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def sent_key(request: Request) -> str:
    if key := request.headers.get("x-api-key", "").strip():
        return key
    auth = request.headers.get("authorization", "")
    return auth[7:].strip() if auth.lower().startswith("bearer ") else ""


async def identify(key: str) -> Caller | None:
    root = settings().oce_admin_key
    if root and hmac.compare_digest(key.encode(), root.encode()):
        return ROOT
    async with Session() as db:
        q = select(ApiClient).where(ApiClient.key_hash == digest(key), ApiClient.status == "active")
        row = await db.scalar(q)
    if row is None:
        return None
    return Caller(
        row.name, frozenset(row.scopes), tuple(row.namespaces) if row.namespaces is not None else None
    )


def api_off() -> ApiError | None:
    """Why nothing of /v1 answers, or None."""
    if non_agentic():
        return ApiError(403, "agentic_disabled", "agentic features are disabled (NON_AGENTIC=TRUE)")
    if len(settings().oce_admin_key) < MIN_KEY:
        return ApiError(
            503, "control_api_off", "the control API is off: set OCE_ADMIN_KEY (32 or more characters)"
        )
    return None


async def check_in(request: Request) -> None:
    """Who calls, or ApiError. The Gate (router.py) asks before anything of the body is read, so that nobody without
    a key can make the service hold a large one."""
    key = sent_key(request)
    who = await identify(key) if key else None
    if who is None:
        raise ApiError(401, "unauthorized", "send a valid API key in the x-api-key header")
    request.scope["oce.caller"] = who


SCHEME = APIKeyHeader(name="x-api-key", auto_error=False, description="Your API key")


async def caller(request: Request, _: str | None = Security(SCHEME)) -> Caller:
    """The client that the Gate let in. `SCHEME` is only for the OpenAPI document."""
    return request.scope["oce.caller"]


def need(scope: str) -> Callable[..., Awaitable[Caller]]:
    """A dependency: the caller, if it has this scope."""

    async def dep(who: Caller = Depends(caller)) -> Caller:
        if not who.may(scope):
            raise ApiError(403, "forbidden", f"this API key does not have the scope '{scope}'")
        return who

    return dep


@dataclass(frozen=True)
class In:
    """A call inside one namespace."""

    space: Space
    who: Caller


async def open_space(ref: str, who: Caller, *, deleting: bool = False) -> Space:
    space = await spaces.find(ref)
    if space is None or not who.sees(space.key):
        raise not_found(f"namespace '{ref}'")
    if space.status != "active" and not deleting:
        raise ApiError(409, "namespace_deleting", f"namespace '{space.key}' is being deleted")
    return space


def within(scope: str) -> Callable[..., Awaitable[In]]:
    """A dependency for `/v1/namespaces/{namespace}/…`: the namespace, if the caller may use it with this scope."""

    async def dep(namespace: str = Path(description="Key or id of the namespace"),
                  who: Caller = Depends(need(scope))) -> In:  # fmt: skip
        return In(await open_space(namespace, who), who)

    return dep
