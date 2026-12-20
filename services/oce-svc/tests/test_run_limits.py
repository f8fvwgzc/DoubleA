"""What one run may take of what all runs share: the volume, Redis, the memory of oce-svc, the cluster."""

import asyncio
import json
import time
import uuid
from types import SimpleNamespace

import pytest
from app.control import catalog, schemas
from app.control.errors import ApiError
from app.features import mcp
from app.runners import codex, disk, safe_git
from app.runners.base import Control, Stopped

from .test_codex_run import a_run


def settings(monkeypatch, where, **values):
    monkeypatch.setattr(where, "settings", lambda: SimpleNamespace(**values))


def test_sizes():
    assert [disk.size(x) for x in ("5g", "500m", "2Gi", "", "0", "1024")] == [
        5 * 2**30,
        500 * 2**20,
        2**31,
        0,
        0,
        1024,
    ]


async def limited(folder, work):
    await disk.within(folder, await disk.allowed(folder), work)


def test_a_run_that_fills_the_volume_ends(tmp_path, monkeypatch):
    settings(monkeypatch, disk, sandbox_disk="1m", sandbox_driver="docker")
    monkeypatch.setattr(disk, "LOOK_S", 0.05)
    ended = []

    async def work():
        try:
            (tmp_path / "big").write_bytes(b"x" * 3_000_000)
            await asyncio.sleep(30)
        finally:
            ended.append(True)

    with pytest.raises(disk.DiskFull, match="more than SANDBOX_DISK"):
        asyncio.run(asyncio.wait_for(limited(tmp_path, work()), 5))
    assert ended == [True]


def test_a_folder_that_was_too_large_can_be_cleaned_up(tmp_path, monkeypatch):
    """A retry works in the folder of the attempt before it."""
    settings(monkeypatch, disk, sandbox_disk="1m", sandbox_driver="docker")
    monkeypatch.setattr(disk, "LOOK_S", 0.05)
    (tmp_path / "big").write_bytes(b"x" * 3_000_000)

    async def work(then):
        await asyncio.sleep(0.3)
        then()
        await asyncio.sleep(0.3)

    asyncio.run(limited(tmp_path, work((tmp_path / "big").unlink)))
    (tmp_path / "big").write_bytes(b"x" * 3_000_000)
    with pytest.raises(disk.DiskFull):
        asyncio.run(limited(tmp_path, work(lambda: (tmp_path / "more").write_bytes(b"x" * 3_000_000))))


def volume(monkeypatch, blocks=1000, free=1000, files=1000, free_files=1000):
    v = SimpleNamespace(f_blocks=blocks, f_bavail=free, f_frsize=2**20, f_files=files, f_favail=free_files)
    monkeypatch.setattr(disk.os, "statvfs", lambda _: v)


def test_inodes_count_like_bytes(tmp_path, monkeypatch):
    settings(monkeypatch, disk, sandbox_driver="kubernetes", runs_dir=tmp_path)
    for values, free in (
        ({}, 1),
        ({"free": 100}, 0.1),
        ({"free_files": 20}, 0.02),
        ({"files": 0, "free_files": 0}, 1),
        ({"free": 500, "free_files": 2**64 - 1}, 0.5),  # CephFS: `files` is how many there are
    ):
        volume(monkeypatch, **values)
        assert disk.free() == free

    async def du(folder, *how):
        return 300 if "--inodes" in how else 5

    monkeypatch.setattr(disk, "_du", du)
    volume(monkeypatch, files=50_000)
    assert asyncio.run(disk.used(tmp_path)) == 300 * (1000 * 2**20 // 50_000)
    volume(monkeypatch)
    assert asyncio.run(disk.used(tmp_path)) == 300 * 2**16, "one file never counts as megabytes"
    volume(monkeypatch, files=100, free_files=2**64 - 1)
    assert asyncio.run(disk.used(tmp_path)) == 5 * 1024


@pytest.mark.parametrize(("driver", "free", "ours", "early"), [
    ("kubernetes", 100, 800, True), ("kubernetes", 500, 400, False), ("docker", 10, 900, False),
    ("kubernetes", 100, 20, False),  # local-path: other things fill the node's disk
    ("kubernetes", 50, 20, True)])  # soon nothing new could start: every bit helps  # fmt: skip
def test_finished_work_goes_early_only_when_it_helps(tmp_path, monkeypatch, driver, free, ours, early):
    settings(monkeypatch, disk, sandbox_driver=driver, runs_dir=tmp_path)
    volume(monkeypatch, free=free, files=0)

    async def used(_):
        return ours * 2**20

    monkeypatch.setattr(disk, "used", used)
    assert asyncio.run(disk.crowded()) is early


def test_a_stop_is_heard_while_the_sandbox_starts():
    ended = []

    async def start():
        try:
            await asyncio.sleep(30)
        finally:
            ended.append(True)

    async def quick():
        return "started"

    async def main():
        control = Control(uuid.uuid4())
        assert await control.unless_stopped(quick()) == "started"
        asyncio.get_running_loop().call_later(0.05, control.dispatch, {"type": "stop"})
        with pytest.raises(Stopped):
            await control.unless_stopped(start())

    t = time.monotonic()
    asyncio.run(main())
    assert ended == [True] and time.monotonic() - t < 5


@pytest.mark.parametrize("limit", ["1g", ""])
def test_the_end_of_the_work_is_the_end(tmp_path, monkeypatch, limit):
    settings(monkeypatch, disk, sandbox_disk=limit, sandbox_driver="docker")

    async def fine():
        await asyncio.sleep(0)

    async def stopped():
        raise Stopped("stopped by user")

    asyncio.run(limited(tmp_path, fine()))
    with pytest.raises(Stopped):
        asyncio.run(limited(tmp_path, stopped()))


@pytest.mark.parametrize(("driver", "free", "refused"), [("kubernetes", 0.01, True), ("kubernetes", 0.5, False), ("docker", 0.01, False)])  # fmt: skip
def test_nothing_starts_on_a_full_volume(tmp_path, monkeypatch, driver, free, refused):
    settings(monkeypatch, disk, sandbox_driver=driver, runs_dir=tmp_path)
    monkeypatch.setattr(disk, "free", lambda: free)
    if refused:
        with pytest.raises(disk.DiskFull, match="OCE_RUNS_SIZE"):
            disk.room()
    else:
        disk.room()


def test_command_output_is_shown_live_up_to_a_limit(monkeypatch):
    monkeypatch.setattr(codex, "OUTPUT_MAX", 10_000)
    events = []

    async def main():
        run = a_run(events)
        for _ in range(50):
            await run.on_notify("item/commandExecution/outputDelta", {"itemId": "c", "delta": "y" * 50_000})

    asyncio.run(main())
    shown = [d["text"] for kind, d in events if kind == "command.output"]
    assert sum(map(len, shown)) < 10_100 and max(map(len, shown)) == codex.OUTPUT_CAP
    assert "no more command output" in shown[-1] and len(shown) == 3


def test_a_large_piece_of_command_output_is_whole():
    events, text = [], "".join(f"line {i}\n" for i in range(2000))

    async def main():
        await a_run(events).on_notify("item/commandExecution/outputDelta", {"itemId": "c", "delta": text})

    asyncio.run(main())
    assert len(events) > 1 and "".join(d["text"] for _, d in events) == text


def test_a_diff_is_sent_once_a_second_and_the_last_one_always():
    events = []

    async def main():
        run = a_run(events)
        run.diff_at = -10.0
        for i in range(20):
            await run.on_notify("turn/diff/updated", {"diff": f"+{i}"})
        for _ in range(2):
            await run.on_notify("turn/completed", {"turn": {"id": "t", "status": "completed"}})

    asyncio.run(main())
    kinds = [(kind, d.get("diff")) for kind, d in events]
    assert kinds == [("diff", "+0"), ("diff", "+19"), ("turn.finished", None), ("turn.finished", None)]


@pytest.mark.parametrize(("body", "refused"), [
    ({"cpus": "2", "memory": "4g"}, None), ({"cpus": "1.5", "memory": "4096m"}, None), ({}, None),
    ({"cpus": "2.5"}, "cpus"), ({"memory": "5g"}, "memory"), ({"memory": "4097m"}, "memory")])  # fmt: skip
def test_a_sandbox_is_not_larger_than_allowed(monkeypatch, body, refused):
    settings(
        monkeypatch,
        catalog,
        sandbox_cpus="2",
        sandbox_memory="4g",
        sandbox_max_cpus="",
        sandbox_max_memory="",
    )
    box = schemas.SandboxIn(**body)
    if refused:
        with pytest.raises(ApiError, match=refused) as e:
            catalog.check_size(box)
        assert e.value.status == 422
    else:
        catalog.check_size(box)
    settings(
        monkeypatch,
        catalog,
        sandbox_cpus="2",
        sandbox_memory="4g",
        sandbox_max_cpus="8",
        sandbox_max_memory="32g",
    )
    catalog.check_size(box)


def test_a_run_has_few_tool_calls_open_at_once(monkeypatch):
    """The agent's own commands have the key of /mcp too."""
    here, go = [], asyncio.Event()

    async def slow(request, run_id):
        here.append(run_id)
        await go.wait()
        return "done"

    async def get(_):
        return "run"

    monkeypatch.setattr(mcp, "_answer", slow)
    monkeypatch.setattr(mcp, "redis", lambda: SimpleNamespace(get=get))
    monkeypatch.setattr(mcp, "non_agentic", lambda: False)
    request = SimpleNamespace(headers={"authorization": f"Bearer {uuid.uuid4()}"})

    async def main():
        calls = [asyncio.create_task(mcp.mcp(request)) for _ in range(mcp.MAX_CALLS)]
        await asyncio.sleep(0.01)
        refused = await mcp.mcp(request)
        assert refused.status_code == 429 and "open already" in json.loads(refused.body)["detail"]
        go.set()
        assert await asyncio.gather(*calls) == ["done"] * mcp.MAX_CALLS
        assert await mcp.mcp(request) == "done" and not mcp.BUSY

    asyncio.run(main())
    assert len(here) == mcp.MAX_CALLS + 1


def test_git_works_in_files_of_another_owner(tmp_path, monkeypatch):
    """NFS and EFS can show every file under one user id, which is not ours."""

    async def main():
        await safe_git.output("init", "-q", cwd=tmp_path)
        env = safe_git.environment() | {"GIT_TEST_ASSUME_DIFFERENT_OWNER": "1"}
        assert await safe_git.output("status", "--porcelain", cwd=tmp_path, env=env) == b""

    asyncio.run(main())
