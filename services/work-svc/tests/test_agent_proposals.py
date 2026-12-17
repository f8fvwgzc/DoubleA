"""Accepting an agent proposal that a model wrote in a shape no agent can have (R32, review finding
ACCEPT-500-ON-BAD-SKILLS). The db, Cedar and oce-svc are the fakes of tests/test_agents_oce.py."""

import asyncio
import uuid

import pytest
from app.features import agent_proposals
from fastapi import HTTPException

from . import test_agents_oce as base

world = base.world  # the fixture of tests/test_agents_oce.py


@pytest.mark.parametrize("bad", [{"skills": [{"name": "research"}]}, {"key": "Not A Key"}, {"name": ""}])
def test_accept_of_a_proposal_that_is_not_valid_is_422_not_500(world, monkeypatch, bad):
    """oce-svc checks a proposal when it is made and when it is read; this is for a row that still gets through."""
    prop = {"key": "rev", "name": "Reviewer", "status": "pending"} | bad

    async def proposal(*_, **__):
        return base.WS, prop, []

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), base.P, base.Db(world.log)))
    assert (e.value.status_code, e.value.detail) == (422, "the proposal is not valid: reject it")
    assert world.calls == [] and "commit" not in world.log, "nothing was sent to oce-svc and nothing saved"
