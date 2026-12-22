"""Codex plugins of a control namespace's agent (R91, docs/OCE-API.md#plugins).

A plugin lives in a git repository with a marketplace file (`.agents/plugins/marketplace.json`). oce-svc clones the
repository next to the run's checkout, so a private one's token never enters the sandbox, and Codex installs the
plugin from that folder before its session starts. Plugins of one repository (and ref) share its clone: Codex refuses
a second folder with the same marketplace name. A plugin that cannot be installed fails the run: the task was given to
an agent with it.
"""

import asyncio
import json
import shutil
from pathlib import Path

from ..utils import crypto, egress, spaces
from .appserver import AppServer, AppServerError
from .base import RunContext
from .repo import RepoError
from .workspace import git, remote

FOLDER = ".marketplaces"  # in the run's folder, read-only in the sandbox
FILES = (
    ".agents/plugins/marketplace.json",
    ".agents/plugins/api_marketplace.json",
    ".claude-plugin/marketplace.json",
    ".cursor-plugin/marketplace.json",
)  # where Codex looks, in this order


class PluginError(RuntimeError):
    pass


async def _name(repo: Path) -> str | None:
    """The marketplace's name; None: Codex will say what is wrong. Read by git, so a link in the repository leads
    nowhere on this host."""
    for file in FILES:
        try:
            data = json.loads(await git("cat-file", "blob", f"HEAD:{file}", cwd=repo, most=4_000_000))
        except RepoError, ValueError, RecursionError:
            continue
        name = data.get("name") if isinstance(data, dict) else None
        return name if isinstance(name, str) else None
    return None


async def fetch(ctx: RunContext, run_dir: Path) -> list[dict]:
    """Clone what the agent's plugins need → [{key, plugin, path in the sandbox}]. Before the sandbox starts."""
    keys = ctx.agent.get("plugins") or []
    root = run_dir / FOLDER
    await asyncio.to_thread(shutil.rmtree, root, ignore_errors=True)
    if ctx.space is None or not keys:
        return []
    out: list[dict] = []
    clones: dict[tuple[str, str], dict] = {}  # by (address, ref)
    names: dict[str, str] = {}  # marketplace → the first plugin from it
    for key in keys:
        res = await spaces.resource(ctx.space.id, "plugin", key)
        if res is None:
            raise PluginError(f"plugin '{key}' is not in this namespace any more")
        url, ref = res.spec["marketplace"], res.spec.get("ref") or "HEAD"
        try:
            token = crypto.reveal(res.secret) if res.secret else None
            ctx.redactor.add(token)
            if clone := clones.get((url, ref)):
                out.append({"key": key, "plugin": res.spec["plugin"], **clone})
                continue
            into = root / key
            await asyncio.to_thread(into.mkdir, parents=True)
            env = await remote(url, token)
            await git("init", "-q", cwd=into)
            await git(
                "fetch", "-q", "--depth", "1", "--no-tags", url, ref, cwd=into, env=env, redactor=ctx.redactor
            )
            await git("checkout", "-q", "--detach", "FETCH_HEAD", cwd=into)
            commit = (await git("rev-parse", "HEAD", cwd=into)).strip()
            name = await _name(into)
        except (RepoError, egress.EgressError, crypto.SecretsUnavailable) as e:
            raise PluginError(f"plugin '{key}': {e}") from None
        if name is not None and (other := names.setdefault(name, key)) != key:
            raise PluginError(
                f"plugins '{other}' and '{key}' come from different sources (address or ref) that are both named "
                f"'{name[:100]}', and Codex takes one marketplace of a name: give both the same source"
            )
        await asyncio.to_thread(shutil.rmtree, into / ".git", ignore_errors=True)
        clones[url, ref] = clone = {"path": f"/work/{FOLDER}/{key}", "commit": commit}
        out.append({"key": key, "plugin": res.spec["plugin"], **clone})
    return out


async def install(ctx: RunContext, server: AppServer, plugins: list[dict]) -> None:
    files: dict[str, str] = {}  # clone → its marketplace file, as Codex names it
    for p in plugins:
        try:
            if p["path"] not in files:
                added = await server.request("marketplace/add", {"source": p["path"]}, 60)
                name = added["marketplaceName"]
                listed = await server.request("plugin/list", {"cwds": []}, 60)
                files[p["path"]] = next(m["path"] for m in listed["marketplaces"] if m["name"] == name)
            wanted = {"pluginName": p["plugin"], "marketplacePath": files[p["path"]]}
            await server.request("plugin/install", wanted, 120)
        except StopIteration:
            raise PluginError(f"plugin '{p['key']}': Codex did not read its marketplace file") from None
        except AppServerError as e:
            raise PluginError(f"plugin '{p['key']}': {e.message}") from None
    if plugins:
        shown = [{k: p[k] for k in ("key", "plugin", "commit")} for p in plugins]
        await ctx.emit("plugins.ready", {"plugins": shown})
