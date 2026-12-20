"""git on the host in a checkout that an agent wrote (repo.py, workspace.py, codex_plugins.py).

The folder is not trusted: git gets no hooks, no file system monitor, no settings and no keys of this process and its
user. A nested repository would bring settings of its own, and a filter in them is a command that `git status` and
`git add` run: `unnest` takes such repositories away before git looks at the files, and `staged` refuses the rest.
"""

import asyncio
import contextlib
import os
import shutil
import stat
from collections.abc import Iterator
from pathlib import Path

from ..utils.redact import Redactor

BOT = ("DoubleA agent", "agent@agents.doublea.local")
MAX_OUTPUT = 64_000_000  # of a git command that has no limit of its own
BIG_FILE = 32 * 1024 * 1024  # git streams a larger file instead of holding all of it in memory
GIT_TIMEOUT_S = 900
SAFE = ("-c", "safe.directory=*", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-c", "commit.gpgSign=false",
        "-c", "diff.ignoreSubmodules=all", "-c", "gc.auto=0", "-c", "maintenance.auto=false",
        "-c", "merge.conflictStyle=merge", "-c", f"core.bigFileThreshold={BIG_FILE}")  # fmt: skip


class RepoError(Exception):
    pass


class TooLarge(RepoError):
    """git said more than fits in memory."""


def environment(conf: dict[str, str] | None = None, who: tuple[str, str] = BOT) -> dict[str, str]:
    """The environment of every git call. `conf`: settings that must not show in the process list."""
    name, email = who
    env = {key: os.environ[key] for key in ("PATH", "LANG", "TMPDIR") if key in os.environ}
    # HOME: this user's ignore list and ~/.netrc are not for agents (without one, curl asks the system for it)
    env |= {"HOME": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true", "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
            "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}  # fmt: skip
    if conf:
        env["GIT_CONFIG_COUNT"] = str(len(conf))
        for i, (key, value) in enumerate(conf.items()):
            env |= {f"GIT_CONFIG_KEY_{i}": key, f"GIT_CONFIG_VALUE_{i}": value}
    return env


async def _read(pipe: asyncio.StreamReader, most: int) -> bytes:
    out = bytearray()
    while part := await pipe.read(65536):
        out += part
        if len(out) > most:
            raise TooLarge(f"git gave more than {most} bytes")
    return bytes(out)


async def _tail(pipe: asyncio.StreamReader) -> bytes:
    out = b""
    while part := await pipe.read(65536):
        out = (out + part)[-4000:]
    return out


async def _end(proc: asyncio.subprocess.Process) -> None:
    """SIGTERM first: git then takes its lock files away."""
    with contextlib.suppress(ProcessLookupError, TimeoutError):
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), 3)
        finally:
            if proc.returncode is None:
                proc.kill()


async def output(*args: str, cwd: Path, env: dict | None = None, redactor: Redactor | None = None,
                 ok: tuple[int, ...] = (0,), most: int = MAX_OUTPUT) -> bytes:  # fmt: skip
    proc = await asyncio.create_subprocess_exec(
        "git", *SAFE, *args, cwd=cwd, env=env or environment(),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )  # fmt: skip
    try:
        async with asyncio.timeout(GIT_TIMEOUT_S):
            out, err = await asyncio.gather(_read(proc.stdout, most), _tail(proc.stderr))
            await proc.wait()
    except BaseException as e:  # too slow, too much, or the run was stopped: no git may go on in the folder
        await _end(proc)
        if isinstance(e, TimeoutError):
            raise RepoError(f"git {args[0]} took longer than {GIT_TIMEOUT_S} s") from None
        raise
    if proc.returncode not in ok:
        text = (err or out[-4000:]).decode(errors="replace")
        raise RepoError(f"git {args[0]} failed: {(redactor or Redactor()).text(text)[-800:]}")
    return out


async def git(*args: str, **kw) -> str:
    return (await output(*args, **kw)).decode(errors="replace")


def _folders(root: Path) -> Iterator[tuple[Path, list[str], list[str]]]:
    """os.walk, also into folders that an agent closed (chmod). One that cannot be read is an error."""

    def stop(e: OSError) -> None:
        raise e

    def unlock(folder: Path) -> None:
        mode = folder.lstat().st_mode
        if stat.S_ISDIR(mode) and mode & 0o700 != 0o700:
            folder.chmod(stat.S_IMODE(mode) | 0o700)

    unlock(root)
    for top, dirs, files in os.walk(root, onerror=stop):
        for name in dirs:
            unlock(Path(top, name))
        yield Path(top), dirs, files


def unnest(repo: Path) -> list[str]:
    """Nested repositories that the agent made (a `git clone` or `git init` inside) become plain files: git would
    run with their settings, and their content would be missing from the commit. `.GIT` is one too where the file
    system does not tell it from `.git`, and git refuses that name everywhere else."""
    found = []
    try:
        own = (repo / ".git").lstat()
        for here, dirs, files in _folders(repo):
            for name in [n for n in (*dirs, *files) if n.lower() == ".git"]:
                inner = here / name
                if name in dirs:
                    dirs.remove(name)
                if here == repo and os.path.samestat(inner.lstat(), own):
                    continue
                if inner.is_dir() and not inner.is_symlink():
                    for _ in _folders(inner):  # opens every folder, so that it can be deleted
                        pass
                    shutil.rmtree(inner)
                else:
                    inner.unlink()
                found.append(str(here.relative_to(repo)))
            if here != repo and os.path.lexists(here / ".git"):  # git would still find one
                raise RepoError(f"the nested git repository {here.relative_to(repo)} could not be removed")
    except OSError as e:
        raise RepoError(f"the checkout cannot be searched for nested git repositories: {e}") from None
    return found


async def staged(repo: Path) -> bool:
    """Is there something to commit? Never a nested repository that `unnest` did not see: the next `git add` would
    look into it with its own settings."""
    how = ("--cached", "--raw", "-z", "--no-renames", "--ignore-submodules=none")
    raw = await git("diff", *how, "HEAD", cwd=repo)
    parts = raw.split("\0")  # ":<old mode> <new mode> <old id> <new id> <what>", the path, and so on
    files = zip(parts[::2], parts[1::2], strict=False)
    if nested := [path for what, path in files if what.split()[1] == "160000"]:
        await git("read-tree", "HEAD", cwd=repo)
        raise RepoError(f"nested git repositories cannot be committed: {', '.join(nested[:10])}")
    return bool(raw)
