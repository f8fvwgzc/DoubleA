"""Repository snapshots (R28): a GitHub tarball at the head commit, or a local folder (dev only).

GitHub snapshots live in `<cache_dir>/<repo_id>/<sha>/`, the newest `keep_snapshots` are kept.
A local repository must sit under one of REPO_LOCAL_ROOTS.
"""

import asyncio
import shutil
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from ..config import cache_dir, local_roots, section
from . import github_app
from .github_app import GitHubError


class SnapshotError(Exception):
    pass


def _local(path: str) -> tuple[Path, str]:
    root = Path(path).expanduser().resolve()
    allowed = [Path(r).expanduser().resolve() for r in local_roots()]
    if not any(root == a or root.is_relative_to(a) for a in allowed):
        raise SnapshotError("local path is outside REPO_LOCAL_ROOTS")
    if not root.is_dir():
        raise SnapshotError("local path is not a folder")
    sha = None
    if (root / ".git").exists():
        r = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=10
        )
        sha = r.stdout.strip() if r.returncode == 0 else None
    return root, sha or "worktree-" + datetime.now(UTC).strftime("%Y%m%d%H%M%S")


async def take(repo: dict, token: str | None) -> tuple[Path, str, str | None]:
    """→ (folder, sha, default_branch). `token`: repo-scoped read token from work-svc (GitHub only)."""
    if repo["provider"] == "local":
        root, sha = await asyncio.to_thread(_local, repo.get("local_path") or "")
        return root, sha, repo.get("default_branch")
    if not token:
        raise SnapshotError("GitHub App is not configured (Organization settings → GitHub App)")
    try:
        sha, branch = await github_app.head(token, repo["full_name"], repo.get("default_branch"))
        base = cache_dir() / repo["id"]
        dest = base / sha
        if not (dest / ".complete").exists():
            shutil.rmtree(dest, ignore_errors=True)
            await github_app.download(token, repo["full_name"], sha, dest)
            (dest / ".complete").touch()
        _prune(base, keep=int(section("sources").get("keep_snapshots") or 2))
        return dest, sha, branch
    except GitHubError as e:
        raise SnapshotError(str(e)) from e


def _prune(base: Path, keep: int) -> None:
    snaps = sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
    for old in snaps[keep:]:
        shutil.rmtree(old, ignore_errors=True)


def drop(repo_id: str) -> None:
    shutil.rmtree(cache_dir() / repo_id, ignore_errors=True)
