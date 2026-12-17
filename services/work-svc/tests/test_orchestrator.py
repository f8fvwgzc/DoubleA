"""The key `orchestrator` is reserved (R32, R89): nothing creates that agent any more, and nobody may take its key."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import agents
from fastapi import HTTPException

WS = uuid.uuid4()
P = NS(user_id=uuid.uuid4(), workspace_id=WS)


class Db:
    """No agent rows. Any write would be a bug: a workspace starts with no agents."""

    def __init__(self) -> None:
        self.added, self.committed = [], False

    async def execute(self, _q):
        return NS(scalars=lambda: [])

    def add(self, row) -> None:
        self.added.append(row)

    async def commit(self) -> None:
        self.committed = True


@pytest.fixture(autouse=True)
def in_workspace(monkeypatch):
    async def in_ws(*_):
        return WS

    async def no(*_):
        return False

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "is_admin", no)


@pytest.fixture
def untouched(monkeypatch):
    """oce-svc and the agent lookup must not be reached."""

    async def never(*_):
        raise AssertionError("the reserved key must be refused first")

    monkeypatch.setattr(agents, "oce", never)
    monkeypatch.setattr(agents, "find", never)


def test_a_workspace_starts_with_no_agents():
    """GET /agents no longer makes an orchestrator: an empty list, and nothing is written."""
    db = Db()
    assert asyncio.run(agents.list_agents(P, db)) == []
    assert db.added == [] and not db.committed
    assert not hasattr(agents, "ensure_orchestrator")


def test_the_reserved_key_cannot_be_created_or_edited(untouched):
    db = Db()
    body = agents.AgentIn(key="orchestrator", name="Mine", description="takes the reserved key")
    with pytest.raises(HTTPException) as e:
        asyncio.run(agents.save_agent(body, P, db))
    assert (
        e.value.status_code == 409
        and e.value.detail == "the key 'orchestrator' is reserved: pick another key"
    )
    assert db.added == [] and "built in" not in e.value.detail


def test_the_reserved_key_cannot_be_disabled(untouched):
    with pytest.raises(HTTPException) as e:
        asyncio.run(agents.delete_agent("orchestrator", P, Db()))
    assert e.value.status_code == 409 and "reserved" in e.value.detail
