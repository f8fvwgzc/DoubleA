"""GitHub App tokens (R34). The private key stays in work-svc: callers get a short-lived installation token
scoped to one repository and the least permissions they need. Keys and tokens are never logged.

Credentials: the workspace's Organization settings (encrypted), else the dev fallback in `.env`
(GITHUB_APP_ID, GITHUB_APP_PRIVATE_KEY_PATH, GITHUB_APP_INSTALLATION_ID).
"""

import os
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

lazy import httpx
lazy import jwt

ACCESS = {  # what a caller may ask for
    "read": {"contents": "read", "metadata": "read"},  # context-svc snapshots
    "write": {"contents": "write", "pull_requests": "write", "metadata": "read"},  # Codex: branch + PR
}
_cache: dict[tuple[str, int, str, str], tuple[float, str]] = {}


class GitHubError(Exception):
    pass


@dataclass
class AppCreds:
    app_id: str
    private_key: str
    installation_id: int | None = None

    @classmethod
    def from_env(cls) -> AppCreds | None:
        app_id, key = os.environ.get("GITHUB_APP_ID"), os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH")
        if not app_id or not key or not Path(key).is_file():
            return None
        inst = os.environ.get("GITHUB_APP_INSTALLATION_ID")
        return cls(app_id, Path(key).read_text(), int(inst) if inst else None)


def api_url() -> str:
    return os.environ.get("GITHUB_API_URL") or "https://api.github.com"


def app_jwt(creds: AppCreds, now: float | None = None) -> str:
    now = int(now or time.time())
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": creds.app_id}, creds.private_key, "RS256")


def _client(bearer: str) -> httpx.AsyncClient:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "Authorization": f"Bearer {bearer}", "User-Agent": "doublea-work-svc"}  # fmt: skip
    return httpx.AsyncClient(base_url=api_url(), headers=headers, timeout=30)


async def _json(r: httpx.Response, what: str) -> dict:
    if r.status_code >= 400:
        raise GitHubError(f"{what}: GitHub answered {r.status_code}")
    return r.json()


async def repo_token(creds: AppCreds, full_name: str, access: str = "read") -> dict:
    """→ {token, expires_at} for `owner/name` only, with ACCESS[access]. Cached until 5 min before expiry."""
    if access not in ACCESS:
        raise GitHubError(f"unknown access {access!r}")
    async with _client(app_jwt(creds)) as c:
        inst = creds.installation_id or int(
            (await _json(await c.get(f"/repos/{full_name}/installation"), "find installation"))["id"]
        )
        key = (creds.app_id, inst, full_name.lower(), access)
        hit = _cache.get(key)
        if hit and hit[0] > time.time() + 300:
            return {"token": hit[1], "expires_at": datetime.fromtimestamp(hit[0]).astimezone().isoformat()}
        body = {"repositories": [full_name.split("/", 1)[1]], "permissions": ACCESS[access]}
        d = await _json(
            await c.post(f"/app/installations/{inst}/access_tokens", json=body), "installation token"
        )
    _cache[key] = (datetime.fromisoformat(d["expires_at"]).timestamp(), d["token"])
    return {"token": d["token"], "expires_at": d["expires_at"]}
