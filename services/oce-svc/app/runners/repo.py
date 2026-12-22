"""Git for code runs (R34). Runs on the oce-svc host, never inside the sandbox: the GitHub installation token stays
in this process (env-based git config, not argv, not a file), so Codex never sees it. An agent wrote the checkout, so
git runs as in safe_git.py: nothing in it, like a nested repository with a filter, may run a command here.

Agents only ever push `agent/<agent-key>/<issue>`; the default branch is refused here (and by branch protection).
"""

import asyncio
import base64
import contextlib
import os
import re
from pathlib import Path

lazy import httpx

from ..utils.redact import Redactor
from .safe_git import RepoError, TooLarge, environment, git, staged, unnest

# how this host reaches the internet: for a clone and a push only
NETWORK = (
    "HTTPS_PROXY",
    "https_proxy",
    "NO_PROXY",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "GIT_SSL_CAINFO",
)


def branch_name(agent_key: str, issue: str | None, run_id: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", (issue or "").lower()).strip("-.")
    return f"agent/{agent_key}/{slug or run_id[:8]}"


def auth_env(token: str | None, host: str = "github.com") -> dict[str, str]:
    """The environment of a clone or push: the token, for this host alone."""
    conf = {}
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        conf[f"http.https://{host}/.extraheader"] = f"AUTHORIZATION: basic {basic}"
    return environment(conf) | {name: os.environ[name] for name in NETWORK if name in os.environ}


def check_push(branch: str, default_branch: str | None) -> None:
    if not branch.startswith("agent/") or branch in {default_branch, "main", "master"}:
        raise RepoError(f"refusing to push '{branch}': agents push only agent/<key>/<issue> branches")


async def prepare(run_dir: Path, gh: dict | None, branch: str, redactor: Redactor) -> dict:
    """Clone the project's repo (or start an empty one) into <run_dir>/repo and create the agent branch.
    A task thread's folder (R87) already holds the clone: keep it, on its branch, with the earlier work."""
    repo = run_dir / "repo"
    if (repo / ".git").is_dir():
        current = (await git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo)).strip()
        base = (await git("config", "--default", "main", "--get", "doublea.base", cwd=repo)).strip()
        return {"branch": current, "base": base, "path": str(repo), "reused": True}
    await asyncio.to_thread(run_dir.mkdir, parents=True, exist_ok=True)
    if gh:
        host = gh.get("host") or "github.com"
        url = f"https://{host}/{gh['repo']}.git"
        base = gh.get("default_branch") or "main"
        await git("clone", "--depth", "50", "--branch", base, url, str(repo), cwd=run_dir,
                  env=auth_env(gh["token"], host), redactor=redactor)  # fmt: skip
    else:
        base = "main"
        repo.mkdir(exist_ok=True)
        await git("init", "-b", base, cwd=repo)
        await git("commit", "--allow-empty", "-m", "start", cwd=repo)
    await git("checkout", "-b", branch, cwd=repo)
    await git("config", "doublea.base", base, cwd=repo)
    await _delivered(repo)
    return {"branch": branch, "base": base, "path": str(repo)}


async def _delivered(repo: Path) -> None:
    """All commits up to here are where people see them. One whose push failed is not, and the next run brings it."""
    await git("config", "doublea.delivered", (await git("rev-parse", "HEAD", cwd=repo)).strip(), cwd=repo)


async def finish(run_dir: Path, gh: dict | None, info: dict, title: str, body: str, author: tuple[str, str],
                 redactor: Redactor) -> dict:  # fmt: skip
    """Commit what Codex changed; with a GitHub repo push the agent branch and open a PR."""
    repo = run_dir / "repo"
    await asyncio.to_thread(unnest, repo)
    await git("add", "-A", cwd=repo)
    if await staged(repo):
        await git("commit", "-m", title, cwd=repo, env=environment(who=author))
    else:
        done = (await git("config", "--default", "", "--get", "doublea.delivered", cwd=repo)).strip()
        if done in ("", (await git("rev-parse", "HEAD", cwd=repo)).strip()):
            return {"changed": False}
    stat = await git("show", "--stat", "--format=%H", "HEAD", cwd=repo)
    out = {"changed": True, "commit": stat.split("\n", 1)[0].strip(), "stat": stat.split("\n", 1)[-1][-4000:],
           "branch": info["branch"]}  # fmt: skip
    if not gh:
        with contextlib.suppress(TooLarge):  # the commit is in the run's folder all the same
            out["patch"] = (await git("format-patch", "-1", "--stdout", "HEAD", cwd=repo))[-200_000:]
        await _delivered(repo)
        return out
    check_push(info["branch"], info["base"])
    host = gh.get("host") or "github.com"
    await git("push", "origin", f"HEAD:refs/heads/{info['branch']}", cwd=repo,
              env=auth_env(gh["token"], host), redactor=redactor)  # fmt: skip
    out["pull_request"] = await open_pr(gh, info, title, body, redactor)
    await _delivered(repo)
    return out


async def open_pr(gh: dict, info: dict, title: str, body: str, redactor: Redactor) -> str:
    api = (gh.get("api") or "https://api.github.com").rstrip("/")
    headers = {"Authorization": f"Bearer {gh['token']}", "Accept": "application/vnd.github+json",
               "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "doublea-oce-svc"}  # fmt: skip
    payload = {"title": title, "head": info["branch"], "base": info["base"], "body": body}
    async with httpx.AsyncClient(timeout=30) as c:
        r = await c.post(f"{api}/repos/{gh['repo']}/pulls", json=payload, headers=headers)
        if r.status_code == 422:  # a later run on the same task thread (R87): the branch's PR already exists
            owner = gh["repo"].split("/")[0]
            q = await c.get(f"{api}/repos/{gh['repo']}/pulls", headers=headers,
                            params={"head": f"{owner}:{info['branch']}", "state": "open"})  # fmt: skip
            if q.status_code == 200 and q.json():
                return q.json()[0]["html_url"]
    if r.status_code not in (200, 201):
        raise RepoError(f"GitHub PR failed ({r.status_code}): {redactor.text(r.text)[:300]}")
    return r.json()["html_url"]
