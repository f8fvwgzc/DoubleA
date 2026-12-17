"""Microsoft Entra ID sign-in: OIDC authorization code + PKCE for a confidential web app (R60).

Off unless ENTRA_TENANT_ID, ENTRA_CLIENT_ID and ENTRA_CLIENT_SECRET are set (root .env, never committed).
`start` keeps state, nonce, the PKCE verifier and a hash of a browser-binding cookie in Redis for 10 minutes
(one-time, any instance can finish); `finish` checks that the same browser came back (no login CSRF), swaps the
code for tokens and validates the ID token: RS256 signature from the tenant's JWKS, issuer, audience, expiry,
nonce and tenant. The caller maps `tid:oid` to a DoubleA user (providers.py).

Redirect URI: Entra takes plain http only for `http://localhost`, so locally the callback lives on
ENTRA_REDIRECT_BASE=http://localhost:8080 (the ingress) and hands the browser back to the app host.
In the cloud the base is the https app host. Register `<base>/api/v1/auth/entra/callback` as a "Web" redirect URI.
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
from functools import lru_cache
from urllib.parse import urlencode, urlparse

from pydantic_settings import BaseSettings, SettingsConfigDict
lazy import httpx
lazy import jwt

from ..config import settings
from .redis import redis

STATE_TTL_S = 600
SCOPE = "openid profile email"
BIND_COOKIE = "dx_entra"  # host-only on the redirect host; its hash sits in the state record
CALLBACKS = {"app": "/api/v1/auth/entra/callback"}
# Shown to people instead of Microsoft's own error text (the callback query is attacker-controlled).
ERRORS = {"access_denied": "Microsoft sign-in was cancelled or is not allowed for this account."}
log = logging.getLogger("work-svc.entra")
GUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class EntraError(Exception):
    pass


class Verified(dict):
    """ID token claims that `verify` checked. The provider takes only this type, never JSON from a request."""


class EntraSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ENTRA_", env_file=None, extra="ignore")

    tenant_id: str = ""  # directory (tenant) id, a GUID: single-tenant app
    client_id: str = ""
    client_secret: str = ""
    authority: str = "https://login.microsoftonline.com"
    redirect_base: str = ""  # default: PUBLIC_URL. Locally http://localhost:8080 (Entra rule, see above)


@lru_cache
def conf() -> EntraSettings:
    return EntraSettings()


def enabled() -> bool:
    c = conf()
    return bool(c.tenant_id and c.client_id and c.client_secret) and bool(GUID.match(c.tenant_id.lower()))


def _base() -> str:
    c = conf()
    return f"{c.authority.rstrip('/')}/{c.tenant_id.lower()}"


def issuer() -> str:
    return f"{_base()}/v2.0"


def redirect_base() -> str:
    return (conf().redirect_base or settings().public_url).rstrip("/")


def callback_uri(purpose: str) -> str:
    return redirect_base() + CALLBACKS[purpose]


def on_redirect_host(host: str | None) -> bool:
    """Is this request on the redirect host? Start there, so the binding cookie comes back to the callback."""
    return (host or "").lower() == urlparse(redirect_base()).netloc.lower()


def error_text(error: str) -> str:
    return ERRORS.get(error, "Microsoft sign-in failed. Try again or use your password.")


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def start(purpose: str, next_url: str, extra: dict | None = None) -> tuple[str, str]:
    """Remember this attempt. Returns (Microsoft authorize URL, binding value for the BIND_COOKIE cookie)."""
    if not enabled():
        raise EntraError("Microsoft sign-in is not set up")
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    binding, redirect_uri = secrets.token_urlsafe(32), callback_uri(purpose)
    record = {
        "nonce": nonce,
        "verifier": verifier,
        "purpose": purpose,
        "next": next_url,
        "redirect": redirect_uri,
        "bind": _hash(binding),
        "extra": extra or {},
    }
    await redis().set(f"entra:state:{state}", json.dumps(record), ex=STATE_TTL_S)
    params = {
        "client_id": conf().client_id,
        "response_type": "code",
        "response_mode": "query",
        "redirect_uri": redirect_uri,
        "scope": SCOPE,
        "state": state,
        "nonce": nonce,
        "code_challenge": _challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{_base()}/oauth2/v2.0/authorize?{urlencode(params)}", binding


async def finish(code: str, state: str, purpose: str, binding: str | None) -> tuple[Verified, dict]:
    """Code + state from the callback + the browser's binding cookie -> (validated claims, the start record)."""
    raw = await redis().getdel(f"entra:state:{state}") if state else None
    if not raw:
        raise EntraError("sign-in expired or already used, try again")
    rec = json.loads(raw)
    if rec["purpose"] != purpose or rec["redirect"] != callback_uri(purpose):
        raise EntraError("sign-in does not match this page, try again")
    if not binding or not hmac.compare_digest(rec.get("bind", ""), _hash(binding)):
        raise EntraError("sign-in was started in another browser, try again")
    try:
        r = await _token(code, rec)
        body = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise EntraError("Microsoft could not be reached, try again") from e
    if r.status_code != 200 or "id_token" not in body:
        log.warning("entra token error %s codes=%s", body.get("error"), body.get("error_codes"))  # no secrets
        raise EntraError("Microsoft did not accept the sign-in")
    return await verify(body["id_token"], rec["nonce"]), rec


async def _token(code: str, rec: dict) -> httpx.Response:
    async with httpx.AsyncClient(timeout=15) as client:
        return await client.post(
            f"{_base()}/oauth2/v2.0/token",
            data={
                "grant_type": "authorization_code",
                "client_id": conf().client_id,
                "client_secret": conf().client_secret,
                "code": code,
                "redirect_uri": rec["redirect"],
                "code_verifier": rec["verifier"],
                "scope": SCOPE,
            },
        )


@lru_cache
def _jwks() -> jwt.PyJWKClient:
    # Key set cached 1 h, refetched on an unknown kid; no per-kid cache, so a revoked key stops working within 1 h.
    return jwt.PyJWKClient(f"{_base()}/discovery/v2.0/keys", cache_keys=False, lifespan=3600, timeout=10)


async def verify(id_token: str, nonce: str) -> Verified:
    """Validate an Entra v2.0 ID token for this app and tenant; raise EntraError otherwise."""
    try:
        key = await asyncio.to_thread(
            _jwks().get_signing_key_from_jwt, id_token
        )  # kid lookup, refetch on miss
        claims = jwt.decode(
            id_token,
            key.key,
            algorithms=["RS256"],
            audience=conf().client_id,
            issuer=issuer(),
            leeway=120,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as e:
        raise EntraError(f"invalid Microsoft ID token: {e}") from e
    if not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise EntraError("invalid Microsoft ID token: nonce")
    if str(claims.get("tid", "")).lower() != conf().tenant_id.lower() or not claims.get("oid"):
        raise EntraError("invalid Microsoft ID token: tenant or object id")
    return Verified(claims)


def external_id(claims: Verified) -> str:
    """The stable key Microsoft recommends: tenant id + object id (never email or UPN)."""
    return f"{str(claims['tid']).lower()}:{str(claims['oid']).lower()}"


def verified_email(claims: Verified) -> str | None:
    """The email only when Entra says its domain is verified (optional claim xms_edov) and not a guest."""
    edov = claims.get("xms_edov")
    if edov not in (True, 1, "1", "true", "True") or str(claims.get("acct", "0")) == "1":
        return None
    email = str(claims.get("email") or "").strip().lower()
    return email or None
