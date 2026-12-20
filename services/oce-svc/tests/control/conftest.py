"""The control API against a real oce-svc process, Postgres and Redis (R91); Codex and the services around are fakes.

Runs only with OCE_TEST_DATABASE_URL (postgresql://user:pass@host:port/db, a superuser: each session makes its own
database and drops it) and OCE_TEST_REDIS_URL (a throwaway Redis: it is emptied first, so one test session at a time
uses it). `make oce-itest` starts both.
"""

import contextlib
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from cryptography.fernet import Fernet
from redis import Redis

HERE, SVC = Path(__file__).parent, Path(__file__).parents[2]
PG, REDIS = os.environ.get("OCE_TEST_DATABASE_URL"), os.environ.get("OCE_TEST_REDIS_URL")
ADMIN = "test-admin-key-" + "0" * 24
OPENAI_KEY = "sk-fake-" + "0" * 30


def pytest_collection_modifyitems(items):
    if not (PG and REDIS):
        for i in items:
            if Path(i.fspath).is_relative_to(HERE) and "service" in getattr(i, "fixturenames", ()):
                i.add_marker(
                    pytest.mark.skip(
                        reason="needs OCE_TEST_DATABASE_URL and OCE_TEST_REDIS_URL (make oce-itest)"
                    )
                )


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sql(statement: str) -> None:
    import asyncio

    import asyncpg

    async def go():
        c = await asyncpg.connect(PG)
        try:
            await c.execute(statement)
        finally:
            await c.close()

    asyncio.run(go())


def rows(service: Service, query: str, *args) -> list:
    """What a statement on the service's own database gives: for states that no call can make."""
    import asyncio

    import asyncpg

    async def go():
        c = await asyncpg.connect(service.env["OCE_DATABASE_URL"].replace("+asyncpg", ""))
        try:
            return await c.fetch(query, *args)
        finally:
            await c.close()

    return asyncio.run(go())


class Service:
    """The running process: `svc.call(...)` as the admin, `svc.env` to start it again with other settings."""

    def __init__(self, tmp: Path, env: dict, port: int, world: int):
        self.tmp, self.env, self.port, self.world_port = tmp, env, port, world
        self.base, self.world = f"http://127.0.0.1:{port}", f"http://127.0.0.1:{world}"
        self.http = httpx.Client(base_url=f"{self.base}/v1", headers={"x-api-key": ADMIN}, timeout=120)
        self.proc: subprocess.Popen | None = None

    def start(self, **env: str) -> None:
        with (self.tmp / "svc.log").open("a") as log:
            self.proc = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port), "--timeout-graceful-shutdown", "2"],
                cwd=SVC, env=self.env | env, stdout=log, stderr=log)  # fmt: skip
        wait_up(f"{self.base}/healthz", self.proc, self.tmp / "svc.log")

    def stop(self) -> None:
        if self.proc:
            self.proc.terminate()
            try:
                self.proc.wait(20)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()

    def call(self, method: str, path: str, body=None, want: int | None = 200, key: str | None = None, **kw):
        """The JSON answer; `want` is the status it must have (None: any)."""
        headers = kw.pop("headers", {}) | ({"x-api-key": key} if key else {})
        r = self.http.request(method, path, json=body, headers=headers, **kw)
        if want is not None:
            assert r.status_code == want, f"{method} {path} → {r.status_code}: {r.text[:800]}"
        return r.json() if r.content and "json" in r.headers.get("content-type", "") else r.text

    def seen(self, kind: str) -> list[dict]:
        """What the services around got (world.py)."""
        lines = (self.tmp / "world.log").read_text().splitlines()
        return [x for x in map(json.loads, lines) if x["kind"] == kind]

    # ---------- shortcuts ----------
    def space(self, **more) -> str:
        key = f"team-{uuid.uuid4().hex[:8]}"
        self.call("POST", "/namespaces", {"key": key, "openai": {
            "api_key": OPENAI_KEY, "base_url": f"{self.world}/v1",
            "models": [{"id": "gpt-5.6-terra", "efforts": ["low", "medium"]}]}, **more}, 201)  # fmt: skip
        return key

    def agent(self, ns: str, key: str = "coder", **more) -> str:
        self.call(
            "PUT",
            f"/namespaces/{ns}/agents/{key}",
            {"name": key.title(), "instructions": "You work.", **more},
        )
        return key

    def billing(self, ns: str) -> None:
        self.call("PUT", f"/namespaces/{ns}/services/billing", {
            "base_url": f"{self.world}/billing", "auth": {"type": "header", "header": "X-Api-Key"}, "secret": "svc-secret-1234567890",
            "tools": [{"name": "create_invoice", "description": "Make an invoice", "method": "POST", "path": "/invoices/{customer}",
                       "params": {"type": "object", "properties": {"customer": {"type": "string"}, "amount": {"type": "integer"}},
                                  "required": ["customer"]}}]})  # fmt: skip

    def group(self, ns: str, tasks: list[dict], **more) -> dict:
        return self.call(
            "POST", f"/namespaces/{ns}/task-groups", {"name": "Work", "tasks": tasks, **more}, 201
        )

    def ended(self, ns: str, group: dict | str, wait_s: int = 60) -> dict:
        """The group once it ended or waits for a person (`wait_s` is the longest wait)."""
        gid = group if isinstance(group, str) else group["id"]
        path = f"/namespaces/{ns}/task-groups/{gid}"
        return self.until(lambda: self.call("GET", path, params={"wait_s": wait_s}),
                          lambda g: not any(t["run_status"] == "waiting" for t in g["tasks"]))  # fmt: skip

    def until(self, read, ok, wait_s: float = 30):
        """Read again until `ok(answer)`."""
        end = time.monotonic() + wait_s
        while not ok(got := read()):
            assert time.monotonic() < end, f"not in {wait_s} s: {json.dumps(got)[:800]}"
            time.sleep(0.1)
        return got


def task(key: str, steps: str, **more) -> dict:
    return {"key": key, "title": key, "instructions": steps, "agent": "coder", **more}


def wait_up(url: str, proc: subprocess.Popen, log: Path) -> None:
    for _ in range(300):
        with contextlib.suppress(httpx.HTTPError):
            if httpx.get(url, timeout=2).status_code < 500:
                return
        assert proc.poll() is None, log.read_text()[-3000:]
        time.sleep(0.1)
    raise AssertionError(f"{url} did not start: {log.read_text()[-3000:]}")


@pytest.fixture(scope="session")
def service(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("oce")
    name = f"oce_test_{uuid.uuid4().hex[:10]}"
    sql(f'CREATE DATABASE "{name}"')
    u = urlsplit(PG)
    url = f"postgresql+asyncpg://{u.netloc}/{name}"
    r = urlsplit(REDIS)
    Redis.from_url(REDIS).flushall()
    port, world = free_port(), free_port()
    keep = {
        k: v
        for k, v in os.environ.items()
        if k in ("PATH", "HOME", "LANG", "TMPDIR", "UV_PYTHON_INSTALL_DIR")
    }
    env = keep | {
        "NON_AGENTIC": "FALSE", "OCE_DATABASE_URL": url, "REDIS_HOST": r.hostname, "REDIS_PORT": str(r.port or 6379),
        "OCE_ADMIN_KEY": ADMIN, "OCE_SECRETS_KEY": Fernet.generate_key().decode(), "OCE_RUNS_DIR": str(tmp / "runs"),
        "SANDBOX_MAX_CPUS": "4", "SANDBOX_MAX_MEMORY": "8g",
        "OCE_EGRESS_ALLOW_HOSTS": "127.0.0.1", "OCE_MCP_URL": f"http://127.0.0.1:{port}/mcp", "OCE_TASK_TICK_S": "0.3",
        "CODEX_CMD": json.dumps([sys.executable, str(HERE / "fake_codex.py"), "{run}", "{dir}"]),
        "WORK_SVC_URL": "", "OCC_URL": "", "OCC_API_KEY": "", "OPENAI_API_KEY": "",
    }  # fmt: skip
    procs = []
    svc = Service(tmp, env, port, world)
    try:
        sql_env = env | {"PYTHONPATH": str(SVC)}
        import asyncio

        import asyncpg

        async def schema():
            c = await asyncpg.connect(f"postgresql://{u.netloc}/{name}")
            await c.execute("CREATE SCHEMA oce")
            await c.close()

        asyncio.run(schema())
        up = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=SVC, env=sql_env, capture_output=True, text=True, check=False)  # fmt: skip
        assert up.returncode == 0, up.stderr[-3000:]
        with (tmp / "world.out").open("w") as out:
            procs.append(subprocess.Popen([sys.executable, str(HERE / "world.py"), str(world), str(tmp / "world.log")], env=env, stdout=out, stderr=out))  # fmt: skip
        wait_up(f"http://127.0.0.1:{world}/v1/models", procs[0], tmp / "world.out")
        svc.start()
        yield svc
    finally:
        svc.http.close()
        svc.stop()
        for p in procs:
            p.terminate()
            p.wait(10)
        sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
