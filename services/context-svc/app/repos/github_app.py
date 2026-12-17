"""GitHub snapshots (R28): head commit → tarball → safe extract.

context-svc never holds the GitHub App private key (R34): work-svc mints a short-lived token scoped to one
repository with read access (`secrets.github_token`). Tokens are never logged or returned.
"""

import tarfile
from pathlib import Path, PurePosixPath

lazy import httpx

from ..config import section

MAX_TAR_BYTES = 1_500_000_000
MAX_MEMBERS = 200_000


class GitHubError(Exception):
    pass


def _api() -> str:
    return (section("sources").get("github_app") or {}).get("api") or "https://api.github.com"


def _client(token: str, bearer: bool = True) -> httpx.AsyncClient:
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
               "Authorization": f"{'Bearer' if bearer else 'token'} {token}", "User-Agent": "doublea-context-svc"}  # fmt: skip
    return httpx.AsyncClient(base_url=_api(), headers=headers, timeout=60, follow_redirects=True)


async def _check(r: httpx.Response, what: str) -> dict:
    if r.status_code >= 400:
        raise GitHubError(f"{what}: GitHub answered {r.status_code}")
    return r.json()


async def head(token: str, full_name: str, branch: str | None) -> tuple[str, str]:
    async with _client(token, bearer=False) as c:
        if not branch:
            branch = (await _check(await c.get(f"/repos/{full_name}"), "read repository"))["default_branch"]
        d = await _check(await c.get(f"/repos/{full_name}/commits/{branch}"), "read head commit")
    return d["sha"], branch


async def download(token: str, full_name: str, sha: str, dest: Path) -> None:
    tmp = dest.with_suffix(".tar.gz")
    dest.parent.mkdir(parents=True, exist_ok=True)
    async with _client(token, bearer=False) as c, c.stream("GET", f"/repos/{full_name}/tarball/{sha}") as r:
        if r.status_code >= 400:
            raise GitHubError(f"download tarball: GitHub answered {r.status_code}")
        size = 0
        with tmp.open("wb") as f:
            async for chunk in r.aiter_bytes(1 << 20):
                size += len(chunk)
                if size > MAX_TAR_BYTES:
                    raise GitHubError("repository archive is too large")
                f.write(chunk)
    try:
        safe_extract(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)


def safe_extract(archive: Path, dest: Path) -> int:
    """Regular files and folders only; drop the archive's top folder; refuse paths that escape `dest`."""
    dest.mkdir(parents=True, exist_ok=True)
    root = dest.resolve()
    n = 0
    with tarfile.open(archive, "r:*") as tar:
        for i, m in enumerate(tar):
            if i >= MAX_MEMBERS:
                raise GitHubError("repository archive has too many files")
            if not (m.isfile() or m.isdir()):
                continue  # symlinks, hard links, devices
            parts = PurePosixPath(m.name).parts[1:]
            if not parts or m.name.startswith("/") or ".." in parts:
                continue
            target = (root / Path(*parts)).resolve()
            if not target.is_relative_to(root):
                continue
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            if src is None:
                continue
            with src, target.open("wb") as out:
                while chunk := src.read(1 << 20):
                    out.write(chunk)
            n += 1
    return n
