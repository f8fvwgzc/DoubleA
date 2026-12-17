"""Microsoft Entra ID sign-in (R60): ID token checks, one-time state, PKCE, provider guard. No network, no DB."""

import asyncio
import json
import time
import uuid
from types import SimpleNamespace as NS
from urllib.parse import parse_qs, urlparse

import jwt
import pytest
from app.config import settings
from app.main import app
from app.middleware import providers
from app.utils import entra
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

TENANT, CLIENT = str(uuid.uuid4()), str(uuid.uuid4())
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


class FakeRedis:
    def __init__(self) -> None:
        self.kv: dict[str, str] = {}

    async def set(self, k, v, ex=None):
        self.kv[k] = v
        return True

    async def getdel(self, k):
        return self.kv.pop(k, None)


@pytest.fixture(autouse=True)
def entra_on(monkeypatch):
    env = {"ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": CLIENT, "ENTRA_CLIENT_SECRET": "s3cret",
           "ENTRA_REDIRECT_BASE": "http://localhost:8080"}  # fmt: skip
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    entra.conf.cache_clear()
    fake = FakeRedis()
    monkeypatch.setattr(entra, "redis", lambda: fake)
    monkeypatch.setattr(
        entra, "_jwks", lambda: NS(get_signing_key_from_jwt=lambda _t: NS(key=KEY.public_key()))
    )
    monkeypatch.setattr(settings(), "auth_providers", "local,entra")
    yield fake
    entra.conf.cache_clear()


def id_token(key=KEY, alg="RS256", **over) -> str:
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": CLIENT,
        "sub": "pairwise-sub",
        "oid": str(uuid.uuid4()),
        "tid": TENANT,
        "nonce": "n-1",
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "preferred_username": "ada@contoso.example",
    } | over
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm=alg)


def verify(tok: str, nonce: str = "n-1") -> dict:
    return asyncio.run(entra.verify(tok, nonce))


def test_good_token_is_verified_claims():
    claims = verify(id_token())
    assert isinstance(claims, entra.Verified) and claims["tid"] == TENANT


@pytest.mark.parametrize(
    "tok,nonce",
    [
        (id_token(aud=str(uuid.uuid4())), "n-1"),  # another app
        (id_token(iss="https://login.microsoftonline.com/common/v2.0"), "n-1"),  # wrong issuer
        (id_token(tid=str(uuid.uuid4())), "n-1"),  # another tenant
        (id_token(), "n-2"),  # replayed into another sign-in
        (id_token(exp=int(time.time()) - 3600), "n-1"),  # expired
        (id_token(oid=None), "n-1"),  # no object id
        (id_token(key=OTHER_KEY), "n-1"),  # not signed by Microsoft's key
        (id_token(key="a-shared-secret-that-is-long-enough-000", alg="HS256"), "n-1"),  # alg confusion
    ],
)
def test_bad_tokens_are_refused(tok, nonce):
    with pytest.raises(entra.EntraError):
        verify(tok, nonce)


def _q(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def test_start_uses_pkce_state_nonce_and_a_browser_binding(entra_on):
    url, binding = asyncio.run(entra.start("app", "/"))
    q = _q(url)
    assert url.startswith(f"https://login.microsoftonline.com/{TENANT}/oauth2/v2.0/authorize?")
    assert q["code_challenge_method"] == "S256" and q["response_type"] == "code" and q["nonce"]
    assert (
        q["redirect_uri"] == "http://localhost:8080/api/v1/auth/entra/callback"
    )  # Entra: http only on localhost
    rec = json.loads(entra_on.kv[f"entra:state:{q['state']}"])
    assert entra._challenge(rec["verifier"]) == q["code_challenge"] and rec["nonce"] == q["nonce"]
    assert rec["bind"] == entra._hash(binding) and binding not in json.dumps(rec)


class TokenEndpoint:
    def __init__(self, nonce: str, sent: dict) -> None:
        self.nonce, self.sent = nonce, sent

    def __call__(self, **_):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def post(self, url, data):
        self.sent.update(data)
        return NS(status_code=200, json=lambda: {"id_token": id_token(nonce=self.nonce)})


def test_finish_is_one_time_bound_to_its_browser_and_page(entra_on, monkeypatch):
    sent: dict = {}
    url, binding = asyncio.run(entra.start("app", "/next"))
    q = _q(url)
    monkeypatch.setattr(entra.httpx, "AsyncClient", TokenEndpoint(q["nonce"], sent))
    with pytest.raises(entra.EntraError):  # started for the app, finished for another purpose
        asyncio.run(entra.finish("code", q["state"], "other", binding))
    for wrong in (None, "another-browser"):  # login CSRF: someone else's code + state in this browser
        url, _ = asyncio.run(entra.start("app", "/next"))
        with pytest.raises(entra.EntraError):
            asyncio.run(entra.finish("code", _q(url)["state"], "app", wrong))
    url, binding = asyncio.run(entra.start("app", "/next"))
    q = _q(url)
    monkeypatch.setattr(entra.httpx, "AsyncClient", TokenEndpoint(q["nonce"], sent))
    claims, rec = asyncio.run(entra.finish("code", q["state"], "app", binding))
    assert rec["next"] == "/next" and claims["tid"] == TENANT
    assert (
        sent["code_verifier"]
        and sent["client_secret"] == "s3cret"
        and sent["redirect_uri"] == q["redirect_uri"]
    )
    with pytest.raises(entra.EntraError):  # the same state again
        asyncio.run(entra.finish("code", q["state"], "app", binding))


@pytest.mark.parametrize(
    "extra,expected",
    [
        ({"email": "Ada@Contoso.example", "xms_edov": True}, "ada@contoso.example"),
        ({"email": "ada@contoso.example"}, None),  # domain not verified: never link by it
        ({"email": "ada@contoso.example", "xms_edov": False}, None),
        ({"email": "ada@contoso.example", "xms_edov": True, "acct": 1}, None),  # guest
        ({"preferred_username": "ada@contoso.example", "xms_edov": True}, None),  # UPN is not an email
    ],
)
def test_only_a_verified_email_can_link(extra, expected):
    assert entra.verified_email(entra.Verified({"tid": TENANT, "oid": "o"} | extra)) == expected


def test_external_id_is_tenant_and_object_id():
    assert entra.external_id(entra.Verified({"tid": TENANT.upper(), "oid": "ABC"})) == f"{TENANT}:abc"


def test_provider_takes_only_verified_claims():
    p = providers.get_provider("entra")
    forged = {"oid": str(uuid.uuid4()), "tid": TENANT, "preferred_username": "admin@doublea.test"}
    with pytest.raises(providers.AuthError):
        asyncio.run(p.authenticate(None, {"claims": forged}))


def test_password_login_cannot_use_entra():
    r = TestClient(app).post(
        "/api/v1/auth/login", json={"provider": "entra", "email": "a@b", "password": "x"}
    )
    assert r.status_code == 401


def test_off_without_settings(monkeypatch):
    monkeypatch.setenv("ENTRA_TENANT_ID", "contoso.onmicrosoft.com")  # must be the tenant GUID
    entra.conf.cache_clear()
    assert not entra.enabled() and "entra" not in providers.enabled_providers()
    assert TestClient(app).get("/api/v1/auth/entra/start", follow_redirects=False).status_code == 404


def test_start_route_hops_to_the_redirect_host_then_microsoft():
    r = TestClient(app).get("/api/v1/auth/entra/start", follow_redirects=False)  # Host: testserver
    assert r.status_code == 302 and r.headers["location"].startswith(
        "http://localhost:8080/api/v1/auth/entra/start?bind="
    )
    r = TestClient(app, base_url="http://localhost:8080").get(
        "/api/v1/auth/entra/start", follow_redirects=False
    )
    assert r.status_code == 302 and r.headers["location"].startswith("https://login.microsoftonline.com/")
    assert "dx_entra=" in r.headers["set-cookie"] and "httponly" in r.headers["set-cookie"].lower()


def test_callback_never_echoes_microsofts_error_text():
    c = TestClient(app, base_url="http://localhost:8080")
    r = c.get("/api/v1/auth/entra/callback", params={"error": "x", "error_description": "PHISHING text"},
              follow_redirects=False)  # fmt: skip
    loc = r.headers["location"]
    assert r.status_code == 302 and "PHISHING" not in loc and loc.endswith("/auth/callback?error=cancel")


@pytest.fixture
def app_flow(entra_on, monkeypatch):
    """The app sign-in end to end with Microsoft, the provider and the db faked."""
    from app.db import get_db
    from app.features import entra_login
    from app.schemas.session import LoginOut

    user = NS(id=uuid.uuid4(), is_active=True)

    async def authenticate(_db, cred):
        assert isinstance(cred["claims"], entra.Verified)
        return user

    async def login_out(_db, u):
        assert u is user
        return LoginOut(needs_role_selection=True, selection_token="sel")

    async def fake_db():
        async def get(_model, uid):
            return user if uid == user.id else None

        yield NS(get=get)

    monkeypatch.setattr(entra_login, "redis", lambda: entra_on)
    monkeypatch.setattr(entra_login, "get_provider", lambda _name: NS(authenticate=authenticate))
    monkeypatch.setattr(entra_login, "login_out", login_out)
    app.dependency_overrides[get_db] = fake_db
    yield user
    app.dependency_overrides.pop(get_db, None)


def _sign_in(app_client: TestClient, monkeypatch) -> str:
    """Start on the app host, hop, start on the redirect host, Microsoft answers: returns the ticket."""
    hop = app_client.get("/api/v1/auth/entra/start", follow_redirects=False)
    assert (
        "dx_app_bind=" in hop.headers["set-cookie"]
        and "Path=/api/v1/auth/entra/" in hop.headers["set-cookie"]
    )
    redirect = TestClient(app, base_url="http://localhost:8080")
    ms = redirect.get(hop.headers["location"].removeprefix("http://localhost:8080"), follow_redirects=False)
    q = _q(ms.headers["location"])
    monkeypatch.setattr(entra.httpx, "AsyncClient", TokenEndpoint(q["nonce"], {}))
    back = redirect.get("/api/v1/auth/entra/callback", params={"code": "c", "state": q["state"]},
                        follow_redirects=False)  # fmt: skip
    loc = back.headers["location"]
    assert (
        loc.startswith("http://doublea.localhost:8080/auth/callback?t=") and "#" not in loc
    )  # no token in a URL
    return _q(loc)["t"]


def test_app_sign_in_hands_a_one_time_ticket_to_the_starting_browser(app_flow, monkeypatch):
    browser = TestClient(app, base_url="http://doublea.localhost:8080")
    ticket = _sign_in(browser, monkeypatch)
    r = browser.post("/api/v1/auth/entra/redeem", json={"ticket": ticket})
    assert r.status_code == 200 and r.json()["selection_token"] == "sel"
    assert r.headers["cache-control"] == "no-store"
    assert browser.post("/api/v1/auth/entra/redeem", json={"ticket": ticket}).status_code == 401  # once


def test_a_shared_ticket_link_logs_no_one_in(app_flow, monkeypatch):
    ticket = _sign_in(TestClient(app, base_url="http://doublea.localhost:8080"), monkeypatch)
    victim = TestClient(app, base_url="http://doublea.localhost:8080")  # no dx_app_bind cookie
    assert victim.post("/api/v1/auth/entra/redeem", json={"ticket": ticket}).status_code == 401
    ticket = _sign_in(TestClient(app, base_url="http://doublea.localhost:8080"), monkeypatch)
    victim.cookies.set("dx_app_bind", "guessed", domain="doublea.localhost", path="/api/v1/auth/entra/")
    assert victim.post("/api/v1/auth/entra/redeem", json={"ticket": ticket}).status_code == 401
