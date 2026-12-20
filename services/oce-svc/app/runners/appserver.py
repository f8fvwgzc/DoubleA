"""Client for `codex app-server` over stdio (docs/codex.md): JSON-RPC 2.0 without the "jsonrpc" field, one JSON
object per line. Three kinds of incoming lines: responses (to our requests), notifications (stream), and server
requests (approvals) that we must answer by id.
"""

import asyncio
import contextlib
import itertools
import json
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger("oce.appserver")
Notify = Callable[[str, dict], Awaitable[None]]
Serve = Callable[[str, dict], Awaitable[dict]]
LINE_LIMIT = 32 * 1024 * 1024


class AppServerError(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(f"{code}: {message}")
        self.code, self.message = code, message


class AppServer:
    def __init__(self, argv: list[str], env: dict[str, str], on_notify: Notify, on_request: Serve,
                 preamble: bytes = b""):  # fmt: skip
        # preamble: written first (runners/sandbox.py)
        self.argv, self.env, self.preamble = argv, env, preamble
        self.on_notify, self.on_request = on_notify, on_request
        self.proc: asyncio.subprocess.Process | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._tasks: list[asyncio.Task] = []
        self._write = asyncio.Lock()
        self.stderr: deque[str] = deque(maxlen=50)
        self.closed = asyncio.Event()

    async def start(self) -> None:
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv, env=self.env, limit=LINE_LIMIT,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )  # fmt: skip
        if self.preamble:
            self.proc.stdin.write(self.preamble)
        self._tasks = [asyncio.create_task(self._read()), asyncio.create_task(self._read_err())]

    async def _send(self, msg: dict) -> None:
        if not self.proc or not self.proc.stdin or self.proc.stdin.is_closing():
            raise AppServerError(-32000, "app-server is not running")
        async with self._write:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            await self.proc.stdin.drain()

    async def request(self, method: str, params: dict | None = None, wait_s: float = 120) -> Any:
        rid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await self._send({"id": rid, "method": method, "params": params or {}})
            return await asyncio.wait_for(fut, wait_s)
        finally:
            self._pending.pop(rid, None)

    async def notify(self, method: str, params: dict | None = None) -> None:
        await self._send({"method": method, "params": params or {}})

    async def _read(self) -> None:
        assert self.proc and self.proc.stdout
        try:
            while line := await self.proc.stdout.readline():
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                await self._route(msg)
        finally:
            self.closed.set()
            for f in self._pending.values():
                if not f.done():
                    f.set_exception(AppServerError(-32000, "app-server exited"))

    async def _route(self, msg: dict) -> None:
        if "id" in msg and ("result" in msg or "error" in msg):
            f = self._pending.get(msg["id"])
            if f and not f.done():
                if "error" in msg:
                    e = msg["error"] or {}
                    f.set_exception(AppServerError(e.get("code", -32000), e.get("message", "error")))
                else:
                    f.set_result(msg.get("result"))
        elif "method" in msg and "id" in msg:  # server → client request: answer without blocking the reader
            self._tasks.append(asyncio.create_task(self._answer(msg)))
        elif "method" in msg:
            try:
                await self.on_notify(msg["method"], msg.get("params") or {})
            except Exception:  # noqa: BLE001
                log.exception("notification handler failed for %s", msg["method"])

    async def _answer(self, msg: dict) -> None:
        try:
            result = await self.on_request(msg["method"], msg.get("params") or {})
            await self._send({"id": msg["id"], "result": result})
        except AppServerError as e:
            await self._send({"id": msg["id"], "error": {"code": e.code, "message": e.message}})
        except Exception as e:  # noqa: BLE001
            log.exception("server request %s failed", msg.get("method"))
            with contextlib.suppress(AppServerError):
                await self._send({"id": msg["id"], "error": {"code": -32603, "message": type(e).__name__}})

    async def _read_err(self) -> None:
        assert self.proc and self.proc.stderr
        while line := await self.proc.stderr.readline():
            self.stderr.append(line.decode(errors="replace").rstrip())

    async def close(self, grace_s: float = 5) -> None:
        if self.proc and self.proc.returncode is None:
            if self.proc.stdin and not self.proc.stdin.is_closing():
                self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), grace_s)
            except TimeoutError:
                self.proc.kill()
                with contextlib.suppress(Exception):
                    await self.proc.wait()
        for t in self._tasks:
            t.cancel()
        with contextlib.suppress(TimeoutError):  # an approval that waited for a person closes itself now
            await asyncio.wait_for(asyncio.gather(*self._tasks, return_exceptions=True), grace_s)
