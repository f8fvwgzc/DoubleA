"""python -m app.migrate: what each Pod of oce-svc runs before it starts."""

import asyncio
import os
import subprocess
import sys
import uuid
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import pytest

SVC = Path(__file__).resolve().parents[2]
PG = os.environ.get("OCE_TEST_DATABASE_URL", "")


def sql(url: str, statement: str):
    async def run():
        c = await asyncpg.connect(url)
        try:
            return await c.fetchval(statement)
        finally:
            await c.close()

    return asyncio.run(run())


@pytest.fixture
def database():
    server, name = urlsplit(PG), f"oce_migrate_{uuid.uuid4().hex[:10]}"
    sql(PG, f'CREATE DATABASE "{name}"')
    yield f"{server.netloc}/{name}"
    sql(PG, f'DROP DATABASE "{name}" WITH (FORCE)')


def start(database: str) -> subprocess.Popen:
    keep = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "LANG")}
    env = keep | {"NON_AGENTIC": "FALSE", "OCE_DATABASE_URL": f"postgresql+asyncpg://{database}"}
    return subprocess.Popen([sys.executable, "-m", "app.migrate"], cwd=SVC, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)  # fmt: skip


def test_two_replicas_start_together_on_an_empty_database(database):
    both = [start(database), start(database)]
    for p in both:
        out, _ = p.communicate(timeout=120)
        assert p.returncode == 0, out[-3000:]
    assert sql(f"postgresql://{database}", "SELECT count(*) FROM oce.alembic_version") == 1


def test_the_release_before_starts_on_a_newer_database(database):
    p = start(database)
    assert p.communicate(timeout=120) and p.returncode == 0
    sql(f"postgresql://{database}", "UPDATE oce.alembic_version SET version_num = 'ffffffffffff'")
    p = start(database)
    out, _ = p.communicate(timeout=120)
    assert p.returncode == 0 and "newer than this image" in out
    assert sql(f"postgresql://{database}", "SELECT version_num FROM oce.alembic_version") == "ffffffffffff"
