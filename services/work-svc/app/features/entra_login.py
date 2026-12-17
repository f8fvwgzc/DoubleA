"""Microsoft Entra ID sign-in for the app (R60): the "Sign in with Microsoft" button.

The browser goes to GET /api/v1/auth/entra/start. On the app host this sets the `dx_app_bind` cookie and hops to
the redirect host (Entra takes plain http only on localhost, see utils/entra.py), then to Microsoft.
GET /api/v1/auth/entra/callback checks Microsoft's answer, then sends the browser back to the SPA with
`<PUBLIC_URL>/auth/callback?t=<ticket>` (or `?error=cancel|failed|denied`). The SPA posts the ticket to
POST /api/v1/auth/entra/redeem and gets the same LoginOut as a password login (role picker included).

No token is ever put in a URL. The ticket lasts 60 s, works once, and only with the `dx_app_bind` cookie of the
browser that started, so a shared or planted link logs no one in (login CSRF). 404 unless Entra is on.
"""

import hashlib
import hmac
import json
import secrets
import uuid
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import settings
from ..db import get_db
from ..middleware.providers import AuthError, enabled_providers, get_provider
from ..models import User
from ..schemas.session import LoginOut
from ..utils import entra
from ..utils.redis import redis
from .session import login_out

PREFIX = "/api/v1/auth/entra"
router = APIRouter(prefix=PREFIX, tags=["session"])
PURPOSE, BIND, TICKET_TTL_S = "app", "dx_app_bind", 60
NO_STORE = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
EXPIRED = "Sign-in expired or started in another browser. Try again."


class EntraRedeemIn(BaseModel):
    ticket: str = Field(min_length=10, max_length=128)


def _h(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _secure(url: str) -> bool:
    return url.startswith("https://")


def _to_spa(query: dict) -> RedirectResponse:
    url = f"{settings().public_url.rstrip('/')}/auth/callback?{urlencode(query)}"
    resp = RedirectResponse(url, 302, headers=NO_STORE)
    resp.delete_cookie(entra.BIND_COOKIE, path="/")
    return resp


def _on() -> None:
    if "entra" not in enabled_providers():
        raise HTTPException(404, "Microsoft sign-in is not set up")


@router.get("/start", include_in_schema=False)
async def entra_start(request: Request, bind: str = "") -> RedirectResponse:
    _on()
    on_redirect_host = entra.on_redirect_host(request.headers.get("host"))
    cookie = None
    if (
        not on_redirect_host or not bind
    ):  # bind this browser on the app host (cloud: the app host is the redirect host)
        cookie = secrets.token_urlsafe(32)
        bind = _h(cookie)
    if not on_redirect_host:
        resp = RedirectResponse(
            f"{entra.redirect_base()}{PREFIX}/start?{urlencode({'bind': bind})}", 302, headers=NO_STORE
        )
    else:
        url, binding = await entra.start(PURPOSE, "/", {"app_bind": bind[:128]})
        resp = RedirectResponse(url, 302, headers=NO_STORE)
        resp.set_cookie(entra.BIND_COOKIE, binding, max_age=entra.STATE_TTL_S, httponly=True, samesite="lax",
                        secure=_secure(entra.redirect_base()), path="/")  # fmt: skip
    if cookie:
        resp.set_cookie(BIND, cookie, max_age=entra.STATE_TTL_S, httponly=True, samesite="lax",
                        secure=_secure(settings().public_url), path=f"{PREFIX}/")  # fmt: skip
    return resp


@router.get("/callback", include_in_schema=False)
async def entra_callback(
    request: Request, code: str = "", state: str = "", error: str = "", db: AsyncSession = Depends(get_db)
) -> RedirectResponse:
    _on()
    if error:  # cancelled, or Entra refused (e.g. not assigned to the app); Microsoft's text is never shown
        return _to_spa({"error": "cancel"})
    try:
        claims, rec = await entra.finish(code, state, PURPOSE, request.cookies.get(entra.BIND_COOKIE))
        user = await get_provider("entra").authenticate(db, {"claims": claims})
    except entra.EntraError:
        return _to_spa({"error": "failed"})
    except AuthError:  # no DoubleA user for this Microsoft account, or inactive
        return _to_spa({"error": "denied"})
    ticket = secrets.token_urlsafe(32)
    data = {"user": str(user.id), "bind": rec["extra"].get("app_bind", "")}
    await redis().set(f"entra:ticket:{ticket}", json.dumps(data), ex=TICKET_TTL_S)
    return _to_spa({"t": ticket})


@router.post("/redeem", response_model=LoginOut)
async def entra_redeem(
    body: EntraRedeemIn, request: Request, response: Response, db: AsyncSession = Depends(get_db)
) -> LoginOut:
    """Finish a Microsoft sign-in: the ticket from `/auth/callback?t=`, once, in the browser that started it."""
    _on()
    raw = await redis().getdel(f"entra:ticket:{body.ticket}")
    data = json.loads(raw) if raw else None
    value = request.cookies.get(BIND) or ""
    if not data or not value or not hmac.compare_digest(data["bind"], _h(value)):
        raise HTTPException(401, EXPIRED)
    user = await db.get(User, uuid.UUID(data["user"]))
    if user is None or not user.is_active:
        raise HTTPException(401, EXPIRED)
    response.delete_cookie(BIND, path=f"{PREFIX}/")
    response.headers["Cache-Control"] = "no-store"
    return await login_out(db, user)
