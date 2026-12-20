"""The volume of the checkouts (OCE_RUNS_DIR) is one for all runs: no run may fill it for the others."""

import asyncio
import contextlib
import logging
import os
from collections.abc import Coroutine
from pathlib import Path

from ..config import settings

log = logging.getLogger("oce.disk")
LOOK_S = 20.0
UNITS = {"k": 2**10, "m": 2**20, "g": 2**30, "t": 2**40}
MAX_INODE = 64 * 2**10  # bytes of the volume that one file can stand for
LOW = 0.15  # of the volume: finished work is deleted early (features/task_engine.clean)
NONE = 0.03  # nothing new starts


class DiskFull(RuntimeError):
    pass


def size(text: str) -> int:
    """`5g` in bytes, as Docker writes it; 0 = no limit."""
    text = text.strip().lower().removesuffix("i")
    return int(float(text[:-1]) * UNITS[text[-1]]) if text[-1:] in UNITS else int(text or 0)


async def _du(folder: Path, *how: str) -> int:
    """Files that come and go while it is measured do not matter."""
    p = await asyncio.create_subprocess_exec("du", *how, str(folder), stdout=asyncio.subprocess.PIPE,
                                             stderr=asyncio.subprocess.DEVNULL)  # fmt: skip
    try:
        out, _ = await p.communicate()
    except BaseException:
        with contextlib.suppress(ProcessLookupError):
            p.kill()
        raise
    return int(out.split()[0]) if out.split() else 0


async def used(folder: Path) -> int:
    """What the folder takes of the volume, in bytes. Many small files use up its inodes before its bytes: each file
    counts at least as one inode's part of the volume (16 KiB on ext4)."""
    space = await _du(folder, "-sk") * 1024
    if not own_volume():
        return space
    v = os.statvfs(folder)
    if not _counts_inodes(v):
        return space
    return max(space, await _du(folder, "-s", "--inodes") * min(v.f_blocks * v.f_frsize // v.f_files, MAX_INODE))  # fmt: skip


def _counts_inodes(v: os.statvfs_result) -> bool:
    """Some have no such limit: they say 0, or (CephFS) how many files there are, with no end of free ones."""
    return 0 < v.f_files >= v.f_favail


async def _watch(folder: Path, most: int) -> None:
    while True:
        await asyncio.sleep(LOOK_S)
        if (now := await used(folder)) > most:
            raise DiskFull(f"the task's folder has {now / 2**30:.1f} GiB, more than SANDBOX_DISK ({settings().sandbox_disk}) allows")  # fmt: skip


async def allowed(folder: Path) -> int:
    """How large the folder may get in this run; 0: no limit. One that was too large before may stay so: this run may be
    the one that cleans up, and Codex writes some megabytes of its own."""
    most = size(settings().sandbox_disk)
    return max(most, await used(folder) + most // 10) if most else 0


async def within(folder: Path, most: int, work: Coroutine) -> None:
    """Run `work`, and end it when the folder grows above `most`."""
    if not most:
        return await work
    job, watch = asyncio.create_task(work), asyncio.create_task(_watch(folder, most))
    try:
        await asyncio.wait({job, watch}, return_when=asyncio.FIRST_COMPLETED)
        if not job.done() and watch.done():
            watch.result()
        await job
    finally:
        for t in (job, watch):
            t.cancel()
        await asyncio.gather(job, watch, return_exceptions=True)


def own_volume() -> bool:
    """On a person's computer the disk is theirs, and nearly full is normal."""
    return settings().sandbox_driver == "kubernetes"


def free() -> float:
    """The part of the volume that is free: of its bytes or of its inodes, whichever is less."""
    v = os.statvfs(settings().runs_dir)
    return min(v.f_bavail / v.f_blocks, v.f_favail / v.f_files if _counts_inodes(v) else 1.0)


async def crowded() -> bool:
    """Does it help to delete finished work early? Some storage classes (local-path, NFS) show the disk under the claim,
    which others fill too: then our part must be worth it, or nothing new could start soon."""
    if not own_volume() or (left := await asyncio.to_thread(free)) > LOW:
        return False
    v = os.statvfs(settings().runs_dir)
    return left < 2 * NONE or await used(settings().runs_dir) > 0.05 * v.f_blocks * v.f_frsize


def room() -> None:
    """Before a run starts."""
    if own_volume() and settings().runs_dir.exists() and free() < NONE:
        raise DiskFull("the volume of the checkouts is full: give it more room (OCE_RUNS_SIZE)")
