"""The checkout of a code task (R91), and how the work of one task reaches the next.

Every task has its own folder `<runs>/threads/<namespace>/<task>` (runners/codex.py run_dir_for) with the checkout
`repo`. A new one starts from the repository's default branch (without a repository: from an empty one) and merges
what the tasks before it changed, read from their folders and from their pushed branches: a reviewer may have added
commits there. Everything after that point (`start`) is the task's own work, over all its attempts. At the end it is
committed, and pushed as `agent/<agent>/<task>` when the repository has a token; else the result holds a patch. What
others pushed to that branch is merged before each later attempt and before the push, which is never forced.

git runs here, not in the sandbox, so a token never enters it. The folder was written by an agent, so it is not
trusted: no hooks, no file system monitor, no settings of the checkout or of this machine's user, and no nested
repository. What oce-svc must know about the checkout is in KEPT, beside it, where no sandbox sees it.
"""

import asyncio
import base64
import contextlib
import json
import os
import re
import shutil
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from ..utils import egress
from ..utils.redact import Redactor
from .base import RunContext
from .repo import check_push, open_pr
from .safe_git import BIG_FILE, BOT, RepoError, TooLarge, environment, git, output, staged, unnest

# fixed: every empty checkout starts with the same commit, so that they can be merged
START_DATE = "2026-01-01T00:00:00Z"
MAX_PATCH = 1_000_000
# beside the checkout: {branch, base, start, conflicts not solved yet, had: how many lines of a file look like the start
# of a conflict and are none, config: the text of .git/config, merged: the commit of the last merge with conflicts of
# `_update`, plain: see `_attributes`, undo: only while `_update` merges, the commit before it}
KEPT = "checkout.json"
STARTS, ENDS = (
    "^<<<<<<< ",
    "^>>>>>>> (refs/doublea|origin)/",
)  # what `_merge` writes; the second names our source


async def remote(url: str, token: str | None) -> dict[str, str]:
    """The environment for a clone, fetch or push of a configured address: the token for this host alone, no redirect
    to another one, and the IP address that was checked."""
    scheme, host, port = egress.parse(url)
    ip = await egress.check(url)
    conf = {"http.followRedirects": "false", "protocol.allow": "never", f"protocol.{scheme}.allow": "always"}
    if ip:
        conf["http.curloptResolve"] = f"{host}:{port}:{f'[{ip}]' if ':' in ip else ip}"
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        conf[f"http.{scheme}://{urlsplit(url).netloc}/.extraheader"] = f"AUTHORIZATION: basic {basic}"
    return environment(conf)


def _write(path: Path, text: str) -> None:
    """In one step, and never through a link that an agent put there."""
    fresh = path.with_name(f".{path.name}-{uuid.uuid4().hex}")
    fresh.write_text(text)
    os.replace(fresh, path)


def _attributes(at: Path, plain: bool) -> None:
    """Goes before the repository's own .gitattributes. `plain`: files as they are committed; with another line ending
    than the repository asks for, git sees changes that nobody made, and refuses to merge. The markers: STARTS, ENDS.
    """
    info = at / "info"
    if info.is_symlink():
        info.unlink()
    info.mkdir(exist_ok=True)
    _write(info / "attributes", f"* {'-text ' if plain else ''}conflict-marker-size=7\n")


def reopen(run_dir: Path) -> dict | None:
    """Make a checkout that an agent worked in safe for git → what is KEPT about it; None: there is no checkout.

    Settings in `.git` are commands (a filter, a push address, a credential helper), so they are written anew, and
    the files that would point git to other settings or objects go. So do the locks of a git that was killed: only
    one run works in a folder at a time."""
    at, kept = run_dir / "repo/.git", run_dir / KEPT
    if not kept.is_file() or at.is_symlink() or not at.is_dir():
        return None
    state = json.loads(kept.read_text())
    locks = [*at.glob("*.lock"), *(at / "refs").rglob("*.lock")]
    for p in (at / "commondir", at / "objects/info/alternates", *locks):
        p.unlink(missing_ok=True)
    _write(at / "config", state["config"])
    _attributes(
        at, state.get("plain", False)
    )  # not in a checkout from before: its files are converted already
    return state


async def prepare(ctx: RunContext, run_dir: Path, gh: dict | None, branch: str) -> dict:
    """The checkout, ready for the agent → {branch, base, start, reused, conflicts}."""
    repo = run_dir / "repo"
    if state := await asyncio.to_thread(reopen, run_dir):
        await _same_repository(repo, gh)
        if undo := state.pop("undo", None):  # a merge that was cut off
            await git("reset", "-q", "--hard", undo, cwd=repo)
            _write(run_dir / KEPT, json.dumps(state))
        if gh and gh.get("token"):
            state = await _update(ctx, run_dir, state, await remote(gh["url"], gh["token"]))
        return {k: state[k] for k in ("branch", "base", "start")} | {
            "reused": True, "conflicts": await _unsolved(repo, state)}  # fmt: skip
    (run_dir / KEPT).unlink(missing_ok=True)
    await asyncio.to_thread(shutil.rmtree, repo, ignore_errors=True)  # what a cut start left
    await asyncio.to_thread(repo.mkdir, parents=True)
    env = await remote(gh["url"], gh.get("token")) if gh else None
    base, goes_on = gh["default_branch"] if gh else "main", False
    await git("init", "-q", "-b", base, cwd=repo)
    _attributes(repo / ".git", True)
    if gh:
        await git("remote", "add", "origin", gh["url"], cwd=repo)
        await git("fetch", "-q", "--no-tags", "origin", f"+refs/heads/{base}:refs/remotes/origin/{base}", cwd=repo,
                  env=env, redactor=ctx.redactor)  # fmt: skip
        goes_on = await _fetch_branch(repo, branch, env, ctx.redactor)
        await git("checkout", "-q", "-b", branch, f"origin/{branch if goes_on else base}", cwd=repo)
    else:
        dated = environment() | {"GIT_AUTHOR_DATE": START_DATE, "GIT_COMMITTER_DATE": START_DATE}
        await git("commit", "-q", "--allow-empty", "-m", "start", cwd=repo, env=dated)
        await git("checkout", "-q", "-b", branch, cwd=repo)
    conflicts: list[str] = []
    if not goes_on:  # else the branch holds the earlier work already (its folder was cleaned up)
        for b in ctx.trigger.get("before") or []:
            conflicts += await _merge(ctx, run_dir, repo, b, env)
    since = ("merge-base", f"origin/{base}") if goes_on else ("rev-parse",)
    start = (await git(*since, "HEAD", cwd=repo)).strip()
    info = {"branch": branch, "base": base, "start": start, "conflicts": sorted(set(conflicts))}
    had = await _had(repo) if conflicts else {}
    _write(
        run_dir / KEPT,
        json.dumps(info | {"plain": True, "had": had, "config": (repo / ".git/config").read_text()}),
    )
    return info | {"reused": False}


async def _same_repository(repo: Path, gh: dict | None) -> None:
    """`origin` stays what it was when the task began, while the token and the pull request are the new address's."""
    was = (await git("config", "--default", "", "--get", "remote.origin.url", cwd=repo)).strip()
    now = gh["url"] if gh else ""
    if was != now:
        raise RepoError(f"the address of the repository changed after this task began, from '{was}' to '{now}': "
                        "create a new task group, or set the old address again")  # fmt: skip


async def _unsolved(repo: Path, state: dict) -> list[str]:
    """The conflicts that no attempt solved: the file is still as it was committed, or holds a marker."""
    if not state["conflicts"]:
        return []
    since = state.get("merged", state["start"])
    # the option, for `ignore` in a .gitmodules goes before our setting, and git would look into the agent's repository
    how = ("--name-only", "-z", "--no-renames", "--ignore-submodules=all")
    changed = await git("diff", *how, since, cwd=repo)
    touched, open_ = set(changed.split("\0")), await _marked(repo, state)
    return [f for f in state["conflicts"] if f not in touched or f in open_]


async def _count(repo: Path, pattern: str) -> dict[str, int]:
    """How many lines of each file match."""
    out = await git("grep", "-czE", "-e", pattern, cwd=repo, ok=(0, 1))
    return {f: int(n) for f, n in re.findall(r"([^\0]+)\0(\d+)\n", out)}


async def _had(repo: Path) -> dict[str, int]:
    """Right after the merges: a text about git may hold such lines by itself."""
    ends = await _count(repo, ENDS)
    return {f: n - ends.get(f, 0) for f, n in (await _count(repo, STARTS)).items() if n > ends.get(f, 0)}


async def _marked(repo: Path, state: dict) -> set[str]:
    """The files that still hold a marker of `_merge`, or half of one."""
    had = state.get("had") or {}
    return {
        *await _count(repo, ENDS),
        *(f for f, n in (await _count(repo, STARTS)).items() if n > had.get(f, 0)),
    }


async def _fetch_branch(repo: Path, branch: str, env: dict | None, redactor: Redactor) -> bool:
    """Fetch the branch if the remote has it."""
    ref = f"refs/heads/{branch}"
    if not (await git("ls-remote", "origin", ref, cwd=repo, env=env, redactor=redactor)).strip():
        return False
    # an agent may have put a repository with settings of its own where the project has a submodule
    await git("fetch", "-q", "--no-tags", "--no-recurse-submodules", "origin", f"+{ref}:refs/remotes/origin/{branch}",
              cwd=repo, env=env, redactor=redactor)  # fmt: skip
    return True


async def _merge(ctx: RunContext, run_dir: Path, repo: Path, before: dict, env: dict | None) -> list[str]:
    """Merge the work of one task before this one. A conflict is committed with its markers and the agent is told
    which files to solve: it cannot merge itself, the sandbox keeps .git read-only."""
    other, name = run_dir.parent / before["task_id"], before["key"]
    branch, sources = before["branch"], []
    if env and before.get("pushed") and await _fetch_branch(repo, branch, env, ctx.redactor):
        sources = [f"origin/{branch}"]
    if await asyncio.to_thread(reopen, other):
        local = environment({"protocol.allow": "never", "protocol.file.allow": "always"})
        source = f"refs/doublea/{name}"
        # the other side is a git of its own, and `-c` does not reach it (a volume with another owner: NFS, EFS)
        serve = "git -c 'safe.directory=*' upload-pack"
        await git("fetch", "-q", "--no-tags", "--upload-pack", serve, str(other / "repo"), f"+HEAD:{source}", cwd=repo, env=local)  # fmt: skip
        # the branch alone when it holds all of the folder: two merges could collide twice
        if not sources or await _news(repo, sources[0], source):
            sources.insert(0, source)
    if not sources:
        raise RepoError(f"the work of task '{name}' is gone: create a new task group")
    return [f for source in sources for f in await _join(repo, source, f"the work of task {name}")]


async def _news(repo: Path, ours: str, theirs: str) -> bool:
    """Has `theirs` a commit that `ours` lacks?"""
    return (await git("rev-list", "--count", f"{ours}..{theirs}", cwd=repo)).strip() != "0"


async def _join(repo: Path, source: str, what: str) -> list[str]:
    """Merge a commit → the files with conflicts, which are committed as they are."""
    await git("merge", "-q", "--no-edit", "-m", f"Merge {what}", source, cwd=repo, ok=(0, 1))
    bad = [f for f in (await git("diff", "--name-only", "--diff-filter=U", "-z", cwd=repo)).split("\0") if f]
    if bad:
        await git("add", "-A", cwd=repo)
        await git("commit", "-q", "-m", f"Merge {what}, with conflicts to solve", cwd=repo)
    elif (await git("status", "--porcelain", cwd=repo)).strip():
        raise RepoError(f"{what} could not be merged")
    return bad


async def _update(ctx: RunContext, run_dir: Path, state: dict, env: dict) -> dict:
    """Merge what others pushed to the task's branch, like a reviewer → what is KEPT now, with the conflicts."""
    repo, branch, base = run_dir / "repo", state["branch"], state["base"]
    there = await _fetch_branch(repo, branch, env, ctx.redactor)
    if not there or not await _news(repo, "HEAD", f"origin/{branch}"):
        return state
    # GitHub's "Update branch" merges it: `_stat` must know that this is not the task's work
    await _fetch_branch(repo, base, env, ctx.redactor)
    await _commit(ctx, repo, "Work of an attempt that failed")
    unsolved = await _unsolved(repo, state)
    head = (await git("rev-parse", "HEAD", cwd=repo)).strip()
    _write(run_dir / KEPT, json.dumps(state | {"undo": head}))
    if bad := await _join(repo, f"origin/{branch}", f"what others pushed to {branch}"):
        old = state.get("had") or {}
        state = state | {"conflicts": sorted({*unsolved, *bad}),
                         "had": await _had(repo) | {f: old.get(f, 0) for f in unsolved},
                         "merged": (await git("rev-parse", "HEAD", cwd=repo)).strip()}  # fmt: skip
    _write(run_dir / KEPT, json.dumps(state))
    return state


async def _commit(ctx: RunContext, repo: Path, title: str) -> None:
    """Commit what the agent left in the checkout."""
    name = ctx.agent.get("name") or ""
    if not any(c.isalnum() for c in name):  # git refuses a name of punctuation only
        name = BOT[0]
    if nested := await asyncio.to_thread(unnest, repo):
        said = f"nested git repositories became plain files: {', '.join(nested[:10])}"
        await ctx.emit("error", {"message": said})
    await git("add", "-A", cwd=repo)
    if await staged(repo):
        await git("commit", "-q", "-m", title, cwd=repo, env=environment(who=(name, BOT[1])))


async def _stat(repo: Path, info: dict, gh: dict | None) -> str:
    """The files that the task changed: not those of newer commits of the default branch that somebody merged in."""
    since = info["start"]
    if gh:
        base = (await git("merge-base", f"origin/{info['base']}", "HEAD", cwd=repo)).strip()
        since = (await git("merge-tree", "--write-tree", since, base, cwd=repo, ok=(0, 1))).split("\n", 1)[0]
    return (await git("diff", "--stat=100", since, "HEAD", cwd=repo))[-4000:]


async def finish(ctx: RunContext, run_dir: Path, gh: dict | None, info: dict, title: str, body: str) -> dict:
    """Commit what is left, then push it and open the pull request, or write the patch."""
    repo = run_dir / "repo"
    if not (state := await asyncio.to_thread(reopen, run_dir)):
        raise RepoError("the checkout's .git folder is gone: start the task again")
    title = title.strip() or "Agent change"
    await _commit(ctx, repo, title)
    left = sorted({*state["conflicts"]} & await _marked(repo, state))  # a file without markers was decided on
    state["conflicts"] = left
    _write(run_dir / KEPT, json.dumps(state))
    span = f"{info['start']}..HEAD"
    changed = await _news(repo, info["start"], "HEAD")
    # else the next tasks would build on them, or a pull request
    if left and (changed or ctx.harness.get("sandbox") != "read-only"):
        raise RepoError(f"these files still hold git's conflict markers: {', '.join(left)[:1000]}")
    if not changed:
        return {"changed": False, "pushed": False, **({"conflicts": left} if left else {})}
    pushes = gh and gh.get("token")
    if pushes:
        check_push(info["branch"], info["base"])
        env = await remote(gh["url"], gh["token"])
        await _update_or_fail(ctx, run_dir, state, env)
    out = {"changed": True, "pushed": False, "branch": info["branch"], "base": info["base"],
           "commit": (await git("rev-parse", "HEAD", cwd=repo)).strip(), "stat": await _stat(repo, info, gh)}  # fmt: skip
    if not pushes:
        return out | await _patch(repo, span)
    to = f"HEAD:refs/heads/{info['branch']}"
    await git("push", "-q", "origin", to, cwd=repo, env=env, redactor=ctx.redactor)
    out["pushed"] = True
    if gh.get("pull_requests"):
        await egress.check(gh["api"])
        out["pull_request"] = await open_pr(gh, info, title, body, ctx.redactor)
    return out


async def _update_or_fail(ctx: RunContext, run_dir: Path, state: dict, env: dict) -> None:
    """`_update` right before the push. The agent has ended, so conflicts wait for the next attempt: it merges again."""
    head = (await git("rev-parse", "HEAD", cwd=run_dir / "repo")).strip()
    if bad := (await _update(ctx, run_dir, state, env))["conflicts"]:
        await git("reset", "-q", "--hard", head, cwd=run_dir / "repo")
        _write(run_dir / KEPT, json.dumps(state))
        raise RepoError(f"while the task worked, somebody pushed to {state['branch']} and changed the same lines: "
                        f"{', '.join(bad)[:1000]}. Retry the task: it then solves these conflicts first")  # fmt: skip


async def _patch(repo: Path, span: str) -> dict:
    """{patch}, or {patch_error} when it cannot be in a result: then only a repository with a token helps."""
    hint = "use a repository with a token"
    # git itself reads a whole file into memory for a patch, so a very large one is not tried
    sizes = ("--objects", "--no-object-names", f"--filter=blob:limit={BIG_FILE}", "--filter-print-omitted")
    if "~" in await git("rev-list", *sizes, span, cwd=repo):
        return {"patch_error": f"a changed file has more than {BIG_FILE} bytes: {hint}"}
    # as text; or, when a file is not UTF-8 or holds a NUL (JSON and Postgres would change it), as git's binary form
    for conf in (None, {"diff.default.binary": "true"}):
        try:
            raw = await output("format-patch", "--stdout", "--no-signature", span, cwd=repo, env=environment(conf),
                               most=MAX_PATCH)  # fmt: skip
        except TooLarge:
            return {"patch_error": f"the patch has more than {MAX_PATCH} bytes: {hint}"}
        with contextlib.suppress(UnicodeDecodeError):
            if "\0" not in (text := raw.decode()):
                return {"patch": text}
    return {"patch_error": f"the patch is not UTF-8: {hint}"}


def conflict_note(conflicts: list[str]) -> str:
    if not conflicts:
        return ""
    return ("\n\n## First: solve these conflicts\nThe tasks before this one, or a person on this task's branch, changed "
            "the same lines. These files hold conflict markers (<<<<<<<). Keep what both meant:\n"
            + "\n".join(f"- {f}" for f in conflicts))  # fmt: skip
