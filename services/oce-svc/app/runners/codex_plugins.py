"""Codex plugins of a control namespace's agent (R91, docs/OCE-API.md#plugins).

A plugin lives in a git repository with a marketplace file (`.agents/plugins/marketplace.json`). oce-svc clones the
repository next to the run's checkout, so a private one's token never enters the sandbox, and Codex installs the
plugin from that folder before its session starts. A plugin that cannot be installed fails the run: the task was
given to an agent with it.
"""

import asyncio
import shutil
from pathlib import Path

from ..utils import crypto, egress, spaces
from .appserver import AppServer, AppServerError
from .base import RunContext
from .repo import RepoError
from .workspace import git, remote

FOLDER = ".marketplaces"  # in the run's folder, read-only in the sandbox


class PluginError(RuntimeError):
    pass


async def fetch(ctx: RunContext, run_dir: Path) -> list[dict]:
    """Clone what the agent's plugins need → [{key, plugin, path in the sandbox}]. Before the sandbox starts."""
    keys = ctx.agent.get("plugins") or []
    root = run_dir / FOLDER
    await asyncio.to_thread(shutil.rmtree, root, ignore_errors=True)
    if ctx.space is None or not keys:
        return []
    out = []
    for key in keys:
        res = await spaces.resource(ctx.space.id, "plugin", key)
        if res is None:
            raise PluginError(f"plugin '{key}' is not in this namespace any more")
        into = root / key
        await asyncio.to_thread(into.mkdir, parents=True)
        url, ref = res.spec["marketplace"], res.spec.get("ref") or "HEAD"
        try:
            token = crypto.reveal(res.secret) if res.secret else None
            ctx.redactor.add(token)
            env = await remote(url, token)
            await git("init", "-q", cwd=into)
            await git(
                "fetch", "-q", "--depth", "1", "--no-tags", url, ref, cwd=into, env=env, redactor=ctx.redactor
            )
            await git("checkout", "-q", "--detach", "FETCH_HEAD", cwd=into)
            commit = (await git("rev-parse", "HEAD", cwd=into)).strip()
        except (RepoError, egress.EgressError, crypto.SecretsUnavailable) as e:
            raise PluginError(f"plugin '{key}': {e}") from None
        await asyncio.to_thread(shutil.rmtree, into / ".git", ignore_errors=True)
        path = f"/work/{FOLDER}/{key}"
        out.append({"key": key, "plugin": res.spec["plugin"], "path": path, "commit": commit})
    return out


async def install(ctx: RunContext, server: AppServer, plugins: list[dict]) -> None:
    for p in plugins:
        try:
            added = await server.request("marketplace/add", {"source": p["path"]}, 60)
            name = added["marketplaceName"]
            listed = await server.request("plugin/list", {"cwds": []}, 60)
            file = next(m["path"] for m in listed["marketplaces"] if m["name"] == name)
            await server.request("plugin/install", {"pluginName": p["plugin"], "marketplacePath": file}, 120)
        except StopIteration:
            raise PluginError(f"plugin '{p['key']}': Codex did not read its marketplace file") from None
        except AppServerError as e:
            raise PluginError(f"plugin '{p['key']}': {e.message}") from None
    if plugins:
        shown = [{k: p[k] for k in ("key", "plugin", "commit")} for p in plugins]
        await ctx.emit("plugins.ready", {"plugins": shown})
