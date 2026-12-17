"""Indexing jobs: one worker, one repository at a time (R28). Status goes back to work-svc,
which owns the `repositories` row and emits the event the graph sees.

The queue lives in memory, so a queued repository is reported `pending` to work-svc (a sync on a `ready` or
`error` row too): after a restart `resume()` asks work-svc for repositories still `pending` or `indexing` and
queues them again (indexing is incremental by file sha, so a repeat is cheap). A run that never finishes
(the process dies while indexing) is resumed at most `sources.max_resumes` times, then reported `error`.
A deleted repository is never indexed again, and a run that was under way drops what it wrote."""

import asyncio
import contextlib
import logging
from datetime import UTC, datetime
from pathlib import Path

from ..code import indexer
from ..config import cache_dir, section
from ..utils import work
from . import snapshot
from .blobs import blobs

log = logging.getLogger("jobs")
queue: asyncio.Queue[dict] = asyncio.Queue()
state: dict[str, dict] = {}
removed: set[str] = set()  # deleted repositories: never (re)index them
_told: dict[str, asyncio.Task] = {}  # "pending" reports in flight: a job awaits its own before "indexing"


def enqueue(repo: dict, resumed: bool = False) -> dict:
    rid = repo["id"]
    if rid in removed:
        return {"status": "removed"}
    cur = state.get(rid)
    if cur and cur["status"] in ("queued", "indexing"):
        return cur
    if not resumed:  # a user's connect or Sync starts the resume count again
        _resumes(rid).unlink(missing_ok=True)
    state[rid] = {"status": "queued", "at": datetime.now(UTC).isoformat()}
    queue.put_nowait(repo)
    # Reported `pending`, so a restart before the worker gets here resumes it. No running loop (a sync
    # caller): the job reports when it runs.
    if repo.get("status") not in ("pending", "indexing"):
        with contextlib.suppress(RuntimeError):
            _told[rid] = asyncio.get_running_loop().create_task(_tell(rid, "pending", "queued"))
    return state[rid]


def forget(rid: str) -> None:
    """The repository was deleted: a queued job is skipped, a running one drops what it wrote."""
    removed.add(rid)
    state.pop(rid, None)
    _told.pop(rid, None)


def _resumes(rid: str) -> Path:
    return cache_dir() / rid / ".resumes"


def _bump(rid: str) -> int:
    f = _resumes(rid)
    f.parent.mkdir(parents=True, exist_ok=True)
    n = (int(f.read_text() or 0) if f.exists() else 0) + 1
    f.write_text(str(n))
    return n


async def _tell(rid: str, status: str, detail: str | None = None) -> None:
    """Status to work-svc only (in-memory state unchanged)."""
    try:
        await work.call(
            "repositories.status", {"repository_id": rid, "status": status, "status_detail": detail}
        )
    except Exception as e:  # noqa: BLE001  (work-svc down: the job reports again when it runs)
        log.warning("status report failed for %s: %s", rid, e)


async def _report(repo: dict, status: str, **extra) -> None:
    state[repo["id"]] = {"status": status, "at": datetime.now(UTC).isoformat(), **extra}
    try:
        await work.call("repositories.status", {"repository_id": repo["id"], "status": status, **extra})
    except Exception as e:  # noqa: BLE001  (work-svc down: the next sync reports again)
        log.warning("status report failed for %s: %s", repo["id"], e)


async def _token(repo: dict) -> str | None:
    """A read token for this one repository, minted by work-svc (it keeps the App key, R34)."""
    if repo["provider"] != "github":
        return None
    try:
        d = await work.call(
            "secrets.github_token", {"workspace_id": repo["workspace_id"], "full_name": repo["full_name"]}
        )
    except Exception as e:  # noqa: BLE001  (not configured, GitHub refused, work-svc down)
        raise snapshot.SnapshotError(getattr(e, "message", None) or str(e)) from e
    return d.get("token")


async def run(repo: dict) -> dict:
    rid = repo["id"]
    if rid in removed:
        return {"status": "removed"}
    if (told := _told.pop(rid, None)) is not None:
        await told  # "pending" lands before "indexing"
    await _report(repo, "indexing")
    try:
        root, sha, branch = await snapshot.take(repo, await _token(repo))
        stats = await indexer.index({"id": rid, "ws": repo["workspace_id"]}, root, sha, blobs())
    except snapshot.SnapshotError as e:
        return await _fail(repo, str(e)[:500], str(e))
    except Exception as e:  # noqa: BLE001
        log.exception("indexing %s failed", rid)
        return await _fail(repo, f"indexing failed: {type(e).__name__}", type(e).__name__)
    if rid in removed:  # deleted while it was indexing
        return await _purge(rid)
    _resumes(rid).unlink(missing_ok=True)
    detail = f"{stats['files']} files, {stats['changed']} changed, {stats['seconds']}s"
    await _report(repo, "ready", head_sha=sha, default_branch=branch, status_detail=detail,
                  indexed_at=datetime.now(UTC).isoformat())  # fmt: skip
    state[rid]["stats"] = stats
    return {"status": "ready", **stats}


async def _fail(repo: dict, detail: str, short: str) -> dict:
    if repo["id"] in removed:
        return await _purge(repo["id"])
    await _report(repo, "error", status_detail=detail)
    return {"status": "error", "detail": short}


async def _purge(rid: str) -> dict:
    await indexer.remove(rid)
    snapshot.drop(rid)
    state.pop(rid, None)
    return {"status": "removed"}


async def resume() -> int:
    """Queue again what a restart interrupted. Pages through work-svc `sync.export` (kind repository)."""
    page, after, n = int(section("sync").get("page") or 500), None, 0
    most = int(section("sources").get("max_resumes") or 3)
    while True:
        res = await work.call("sync.export", {"kind": "repository", "after": after, "limit": page,
                                              "workspace_id": None})  # fmt: skip
        for ev in res.get("events") or []:
            d = ev.get("data") or {}
            if not d.get("id") or d.get("status") not in ("pending", "indexing"):
                continue
            if d["status"] == "indexing" and _bump(d["id"]) > most:  # it stopped the process every time
                _resumes(d["id"]).unlink(missing_ok=True)
                await _report(d, "error", status_detail=f"indexing stopped {most} times without finishing "
                                                        "(restart or crash); press Sync to try again")  # fmt: skip
                continue
            enqueue(d, resumed=True)
            n += 1
        after = res.get("next")
        if not after:
            return n


async def resume_soon(every: float = 30.0) -> None:
    """At startup: resume once work-svc answers."""
    while True:
        try:
            n = await resume()
        except Exception as e:  # noqa: BLE001  (work-svc not up yet)
            log.info("resume waits for work-svc: %s", type(e).__name__)
            await asyncio.sleep(every)
            continue
        if n:
            log.info("resumed %d repository job(s) a restart interrupted", n)
        return


async def worker() -> None:
    while True:
        repo = await queue.get()
        try:
            if repo["id"] not in removed:
                await run(repo)
        finally:
            queue.task_done()
