"""Member invites never touch agents: an agent's first membership is its home workspace (agents.at_home)."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import workspaces
from app.models import UserKind
from app.schemas import MemberIn
from fastapi import HTTPException

P = NS(user_id=uuid.uuid4(), workspace_id=uuid.uuid4())


class Db:
    def __init__(self, user) -> None:
        self.user, self.added = user, []

    async def scalar(self, _q):
        return self.user

    def add(self, row) -> None:
        self.added.append(row)


@pytest.fixture(autouse=True)
def admin(monkeypatch):
    async def check(*_):
        return None

    monkeypatch.setattr(workspaces.authz, "check", check)


def invite(db, email: str) -> None:
    body = MemberIn(email=email, role="member", name="X", password="long-enough-pw")
    asyncio.run(workspaces.invite_member(P.workspace_id, body, P, db))


def test_an_existing_agent_cannot_be_invited():
    """Another workspace's admin knows the agent's address (<key>@agents.doublea.local): still no membership."""
    db = Db(NS(id=uuid.uuid4(), kind=UserKind.agent, email="coder@agents.doublea.local"))
    with pytest.raises(HTTPException) as e:
        invite(db, "Coder@Agents.DoubleA.local")
    assert e.value.status_code == 409 and db.added == []


def test_nobody_can_take_an_agent_address_first():
    """A person holding orchestrator@… or a future agent's address would block or hijack that agent."""
    db = Db(None)
    for email in ("orchestrator@agents.doublea.local", "reviewer@agents.doublea.local"):
        with pytest.raises(HTTPException) as e:
            invite(db, email)
        assert e.value.status_code == 422
    assert db.added == []
