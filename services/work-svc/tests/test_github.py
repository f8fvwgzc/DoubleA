"""R34: the GitHub App key stays in work-svc; callers get repo-scoped, least-permission tokens (no network)."""

import asyncio
import json

import httpx
import jwt
from app.utils import github
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PEM = KEY.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                        serialization.NoEncryption()).decode()  # fmt: skip


def test_app_jwt_claims():
    tok = github.app_jwt(github.AppCreds("123", PEM), now=1_800_000_000)
    claims = jwt.decode(
        tok, KEY.public_key(), algorithms=["RS256"], options={"verify_exp": False, "verify_iat": False}
    )
    assert claims["iss"] == "123" and claims["exp"] - claims["iat"] == 600


def test_repo_token_is_scoped_and_cached(monkeypatch):
    seen: list[tuple[str, str, dict | None]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content) if req.content else None
        seen.append((req.method, req.url.path, body))
        assert req.headers["authorization"].startswith("Bearer ")
        if req.url.path == "/repos/acme/api/installation":
            return httpx.Response(200, json={"id": 77})
        return httpx.Response(201, json={"token": f"ghs_{len(seen)}", "expires_at": "2099-01-01T00:00:00Z"})

    def client(bearer: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url="https://gh.test", transport=httpx.MockTransport(handler),
                                 headers={"Authorization": f"Bearer {bearer}"})  # fmt: skip

    monkeypatch.setattr(github, "_client", client)
    github._cache.clear()
    creds = github.AppCreds("123", PEM)
    first = asyncio.run(github.repo_token(creds, "acme/api"))
    again = asyncio.run(github.repo_token(creds, "acme/api"))
    assert first["token"] == again["token"]
    posts = [s for s in seen if s[0] == "POST"]
    assert len(posts) == 1 and posts[0][1] == "/app/installations/77/access_tokens"
    assert posts[0][2] == {"repositories": ["api"], "permissions": {"contents": "read", "metadata": "read"}}
    write = asyncio.run(github.repo_token(creds, "acme/api", "write"))
    assert write["token"] != first["token"]  # separate token, separate cache entry
    try:
        asyncio.run(github.repo_token(creds, "acme/api", "admin"))
        raise AssertionError("unknown access must be refused")
    except github.GitHubError:
        pass
