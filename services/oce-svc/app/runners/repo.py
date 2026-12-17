"""Git for code runs (R34). Runs on the oce-svc host, never inside the sandbox: the GitHub installation token stays
in this process (env-based git config, not argv, not a file), so Codex never sees it.

Agents only ever push `agent/<agent-key>/<issue>`; the default branch is refused here (and by branch protection).
"""

import asyncio
import base64
import os
import re
from pathlib import Path

lazy import httpx

from ..utils.redact import Redactor


class RepoError(Exception):
    pass


def branch_name(agent_key: str, issue: str | None, run_id: str) -> str:
    slug = re.sub(r"[^a-z0-9._-]+", "-", (issue or "").lower()).strip("-.")
    return f"agent/{agent_key}/{slug or run_id[:8]}"


def auth_env(token: str | None, host: str = "github.com") -> dict[str, str]:
    env = {"GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"}
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": f"http.https://{host}/.extraheader",
                "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}  # fmt: skip
    return env


async def git(*args: str, cwd: Path, env: dict | None = None, redactor: Redactor | None = None) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git", *args, cwd=cwd, env={**os.environ, **(env or {})},
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )  # fmt: skip
    out = (await proc.communicate())[0].decode(errors="replace")
    if proc.returncode != 0:
        raise RepoError(f"git {args[0]} failed: {(redactor or Redactor()).text(out)[-800:]}")
    return out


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
    ident = ["-c", "user.name=DoubleA agent", "-c", "user.email=agent@agents.doublea.local"]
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
        await git(*ident, "commit", "--allow-empty", "-m", "start", cwd=repo)
    await git("checkout", "-b", branch, cwd=repo)
    await git("config", "doublea.base", base, cwd=repo)
    return {"branch": branch, "base": base, "path": str(repo)}


async def finish(run_dir: Path, gh: dict | None, info: dict, title: str, body: str, author: tuple[str, str],
                 redactor: Redactor) -> dict:  # fmt: skip
    """Commit what Codex changed; with a GitHub repo push the agent branch and open a PR."""
    repo = run_dir / "repo"
    if not (await git("status", "--porcelain", cwd=repo)).strip():
        return {"changed": False}
    name, email = author
    await git("add", "-A", cwd=repo)
    await git("-c", f"user.name={name}", "-c", f"user.email={email}", "commit", "-m", title, cwd=repo)
    stat = await git("show", "--stat", "--format=%H", "HEAD", cwd=repo)
    out = {"changed": True, "commit": stat.split("\n", 1)[0].strip(), "stat": stat.split("\n", 1)[-1][-4000:],
           "branch": info["branch"]}  # fmt: skip
    if not gh:
        out["patch"] = (await git("format-patch", "-1", "--stdout", "HEAD", cwd=repo))[-200_000:]
        return out
    check_push(info["branch"], info["base"])
    host = gh.get("host") or "github.com"
    await git("push", "origin", f"HEAD:refs/heads/{info['branch']}", cwd=repo,
              env=auth_env(gh["token"], host), redactor=redactor)  # fmt: skip
    out["pull_request"] = await open_pr(gh, info, title, body, redactor)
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
