"""GET /agentic/status asks oce-svc for the caller's workspace only (R88), so a member never sees another
workspace's OpenClaw Enterprise agents. No database: the Cedar check and the oce-svc call are faked."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import agents as feat
from fastapi import HTTPException

WS = uuid.uuid4()


@pytest.fixture
def calls(monkeypatch):
    seen: list = []

    async def in_workspace(_db, p, action):
        seen.append(("check", action))
        if not p.workspace_id:
            raise HTTPException(403, "pick a workspace role to use agents")
        return p.workspace_id

    async def oce(method, params):
        seen.append((method, params))
        return {"oce": {"connected": True}, "agents": []}

    monkeypatch.setattr(feat, "in_workspace", in_workspace)
    monkeypatch.setattr(feat, "oce", oce)
    return seen


def test_status_passes_the_callers_workspace(calls):
    out = asyncio.run(feat.status(NS(workspace_id=WS), NS()))
    assert out == {"oce": {"connected": True}, "agents": []}
    assert calls == [("check", "agent.use"), ("system.status", {"workspace_id": str(WS)})]


def test_status_without_a_workspace_asks_nothing(calls):
    with pytest.raises(HTTPException) as e:
        asyncio.run(feat.status(NS(workspace_id=None), NS()))
    assert e.value.status_code == 403
    assert calls == [("check", "agent.use")]
