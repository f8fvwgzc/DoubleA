"""R28 / R76 with a fake GitHub and a fake work-svc (no network, no key): token → head → tarball → index → status,
errors reported without the token, jobs a restart interrupted are queued again (bounded), a queued Sync is
visible to work-svc, and a deleted repository is never written back."""

import asyncio
import io
import tarfile

import httpx
import pytest
from app.repos import github_app, jobs, snapshot
from app.utils import work
from doublea_common.jsonrpc import RpcError

TOKEN = "ghs_fake-installation-token-123"
REPO = {"id": "r-1", "workspace_id": "w-1", "provider": "github", "full_name": "acme/api", "default_branch": None,
        "status": "pending", "project_ids": ["p-1"]}  # fmt: skip


def _tarball() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, body in (("acme-api-abc123/app/main.py", b"def main():\n    return 1\n"),
                           ("acme-api-abc123/README.md", b"# api\n")):  # fmt: skip
            info = tarfile.TarInfo(name)
            info.size = len(body)
            t.addfile(info, io.BytesIO(body))
    return buf.getvalue()


@pytest.fixture(autouse=True)
def clean_jobs(monkeypatch, tmp_path):
    monkeypatch.setattr(jobs, "state", {})
    monkeypatch.setattr(jobs, "removed", set())
    monkeypatch.setattr(jobs, "queue", asyncio.Queue())
    monkeypatch.setattr(jobs, "cache_dir", lambda: tmp_path)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """Fake GitHub (MockTransport), fake work-svc RPC, fake indexer; returns what each saw."""
    seen: dict = {"github": [], "rpc": [], "indexed": [], "head_status": 200, "token_error": None}

    def github(req: httpx.Request) -> httpx.Response:
        seen["github"].append((req.method, req.url.path, req.headers.get("authorization")))
        if req.url.path == "/repos/acme/api":
            return httpx.Response(200, json={"default_branch": "main"})
        if req.url.path == "/repos/acme/api/commits/main":
            return httpx.Response(seen["head_status"], json={"sha": "abc123"})
        if req.url.path == "/repos/acme/api/tarball/abc123":
            return httpx.Response(200, content=_tarball())
        return httpx.Response(404, json={"message": "Not Found"})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        github_app.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(github), **kw)
    )

    async def call(method, params):
        seen["rpc"].append((method, params))
        if method == "secrets.github_token":
            if seen["token_error"]:
                raise seen["token_error"]
            return {"token": TOKEN, "expires_at": "2026-12-17T11:00:00Z"}
        return {"ok": True}

    async def index(repo, root, sha, blobs=None, analyse=True):
        if seen.get("delete_while_indexing"):
            jobs.forget(repo["id"])
        seen["indexed"].append((repo, sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()),
                                sha))  # fmt: skip
        return {"files": 2, "changed": 2, "removed": 0, "seconds": 0.01}

    monkeypatch.setattr(work, "call", call)

    async def remove(rid):
        seen.setdefault("removed", []).append(rid)

    monkeypatch.setattr(jobs.indexer, "index", index)
    monkeypatch.setattr(jobs.indexer, "remove", remove)
    monkeypatch.setattr(jobs, "blobs", lambda: None)
    monkeypatch.setattr(snapshot, "cache_dir", lambda: tmp_path)
    return seen


def _statuses(seen) -> list[dict]:
    return [p for m, p in seen["rpc"] if m == "repositories.status"]


def test_connected_github_repository_is_indexed_with_a_read_token(fake):
    out = asyncio.run(jobs.run(dict(REPO)))
    assert out["status"] == "ready"
    assert ("secrets.github_token", {"workspace_id": "w-1", "full_name": "acme/api"}) in fake["rpc"]
    assert all(auth == f"token {TOKEN}" for _, _, auth in fake["github"])  # repo-scoped token, never the key
    repo, files, sha = fake["indexed"][0]
    assert repo == {"id": "r-1", "ws": "w-1"} and sha == "abc123"
    assert "app/main.py" in files and "README.md" in files  # top folder of the tarball dropped
    st = _statuses(fake)
    assert [s["status"] for s in st] == ["indexing", "ready"]
    assert st[-1]["head_sha"] == "abc123" and st[-1]["default_branch"] == "main"


def test_github_errors_are_reported_without_the_token(fake):
    fake["head_status"] = 404
    out = asyncio.run(jobs.run(dict(REPO)))
    last = _statuses(fake)[-1]
    assert out["status"] == "error" and last["status"] == "error"
    assert last["status_detail"] == "read head commit: GitHub answered 404"
    assert TOKEN not in str(fake["rpc"][1:]) and not fake["indexed"]


def test_no_github_app_is_a_clear_error(fake):
    fake["token_error"] = RpcError(
        -32010, "GitHub App is not configured (Organization settings → GitHub App)"
    )
    asyncio.run(jobs.run(dict(REPO)))
    assert _statuses(fake)[-1]["status_detail"].startswith("GitHub App is not configured")
    assert not fake["github"]


def test_restart_queues_interrupted_repositories_again(monkeypatch):
    pages = {
        None: {"events": [{"data": {**REPO, "id": "r-1", "status": "pending"}},
                          {"data": {**REPO, "id": "r-2", "status": "ready"}}], "next": "c1"},
        "c1": {"events": [{"data": {**REPO, "id": "r-3", "status": "indexing"}},
                          {"data": {**REPO, "id": "r-4", "status": "error"}}], "next": None},
    }  # fmt: skip
    asked, queued = [], []

    async def call(method, params):
        asked.append((method, params["kind"], params["after"]))
        return pages[params["after"]]

    monkeypatch.setattr(work, "call", call)
    monkeypatch.setattr(jobs, "enqueue", lambda d, resumed=False: queued.append((d["id"], resumed)) or {})
    assert asyncio.run(jobs.resume()) == 2
    assert queued == [("r-1", True), ("r-3", True)]  # ready and error rows wait for a user's Sync
    assert asked == [("sync.export", "repository", None), ("sync.export", "repository", "c1")]


def test_a_queued_sync_is_reported_pending_so_a_restart_resumes_it(fake):
    async def go():
        jobs.enqueue({**REPO, "status": "ready"})  # Sync on an indexed repository, waiting behind other jobs
        jobs.enqueue({**REPO, "status": "ready"})  # asked twice: still one job
        size = jobs.queue.qsize()
        return size, await jobs.run(dict(REPO))  # the worker gets to it before the report went out

    size, out = asyncio.run(go())
    assert size == 1 and out["status"] == "ready"
    assert _statuses(fake)[0] == {"repository_id": "r-1", "status": "pending", "status_detail": "queued"}
    assert [s["status"] for s in _statuses(fake)] == ["pending", "indexing", "ready"]  # in this order
    fake["rpc"].clear()
    jobs.state.clear()
    asyncio.run(
        _queue_and_wait({**REPO, "id": "r-2", "status": "pending"})
    )  # already pending: nothing to say
    assert _statuses(fake) == []


async def _queue_and_wait(repo):
    jobs.enqueue(repo)
    await asyncio.sleep(0)


def test_a_deleted_repository_is_never_written_back(fake):
    jobs.enqueue({**REPO, "status": "pending"})
    jobs.forget("r-1")  # deleted while queued
    assert asyncio.run(jobs.run(dict(REPO))) == {"status": "removed"}
    assert not fake["github"] and not fake["indexed"] and jobs.enqueue(dict(REPO)) == {"status": "removed"}
    jobs.removed.clear()
    fake["delete_while_indexing"] = True  # deleted while its tarball was being indexed
    assert asyncio.run(jobs.run(dict(REPO))) == {"status": "removed"}
    assert fake["removed"] == ["r-1"] and "r-1" not in jobs.state
    assert [s["status"] for s in _statuses(fake)] == ["indexing"]  # never reported ready


def test_a_run_that_never_finishes_is_resumed_a_few_times_then_error(fake, monkeypatch):
    page = {"events": [{"data": {**REPO, "status": "indexing"}}], "next": None}
    real = work.call

    async def call(method, params):
        return page if method == "sync.export" else await real(method, params)

    monkeypatch.setattr(work, "call", call)
    for _ in range(3):  # the process died while indexing, three restarts in a row
        jobs.state.clear()
        assert asyncio.run(jobs.resume()) == 1
    jobs.state.clear()
    assert asyncio.run(jobs.resume()) == 0
    assert _statuses(fake)[-1]["status"] == "error"
    assert "press Sync" in _statuses(fake)[-1]["status_detail"]
    jobs.state.clear()
    jobs.enqueue({**REPO, "status": "error"})  # the user's Sync starts the count again
    assert asyncio.run(jobs.run(dict(REPO)))["status"] == "ready"
    assert not jobs._resumes("r-1").exists()
