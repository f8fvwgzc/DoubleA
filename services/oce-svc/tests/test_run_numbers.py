"""Run numbers (R79): people see "Run #12", never the run's UUID. No database needed here; the counter's
concurrency (row lock of the upsert) was checked live against Postgres."""

import asyncio
import uuid

from app.features import runs
from app.main import app
from app.models import Run, RunCounter
from fastapi.testclient import TestClient
from sqlalchemy.dialects import postgresql


class FakeDb:
    def __init__(self, last: int):
        self.last, self.sql = last, []

    async def execute(self, stmt):
        self.sql.append(str(stmt.compile(dialect=postgresql.dialect())))
        self.last += 1
        return self

    def scalar_one(self) -> int:
        return self.last


def test_next_number_bumps_the_workspace_counter_in_one_upsert():
    db = FakeDb(last=11)
    assert asyncio.run(runs.next_number(db, uuid.uuid4())) == 12
    (sql,) = db.sql
    assert sql.startswith("INSERT INTO oce.run_counters")
    assert "ON CONFLICT (workspace_id) DO UPDATE SET last_number = (oce.run_counters.last_number +" in sql
    assert sql.endswith("RETURNING oce.run_counters.last_number")


def test_number_is_required_and_unique_per_workspace():
    assert not Run.__table__.c.number.nullable
    idx = {i.name: i for i in Run.__table__.indexes}["ix_runs_ws_number"]
    assert idx.unique and [c.name for c in idx.columns] == ["workspace_id", "number"]
    assert [c.name for c in RunCounter.__table__.primary_key] == ["workspace_id"]


def test_run_rows_carry_the_number():
    run = Run(id=uuid.uuid4(), workspace_id=uuid.uuid4(), number=7, agent_key="planner")
    assert runs.out(run)["number"] == 7


def test_by_number_is_hidden_when_non_agentic(monkeypatch):
    monkeypatch.delenv("SERVICE_RPC_TOKEN", raising=False)
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    params = {"workspace_id": str(uuid.uuid4()), "number": 1}
    body = {"jsonrpc": "2.0", "id": 1, "method": "runs.by_number", "params": params}
    assert TestClient(app).post("/rpc", json=body).json()["error"]["code"] == -32003
