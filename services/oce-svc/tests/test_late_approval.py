"""A decision that comes after a pause closed the approval is not told as taken (docs/OCE-API.md, Runs)."""

import asyncio
import uuid
from types import SimpleNamespace

import pytest
from app.control import runs
from app.control.errors import ApiError
from app.control.schemas import ApprovalIn


@pytest.mark.parametrize("kept, late", [("accept", False), (None, False), ("cancel", True)])
def test_who_is_too_late_is_told(monkeypatch, kept, late):
    seen, one = [], uuid.uuid4()

    async def nothing(*a, **kw):
        return {"approval_id": str(one)}

    async def record(*a, **kw):
        seen.append(a[4])

    class Db:
        async def __aenter__(self):
            return SimpleNamespace(scalar=self.scalar)

        async def __aexit__(self, *_):
            return None

        async def scalar(self, _):
            return kept

    monkeypatch.setattr(runs, "find", nothing)
    monkeypatch.setattr(runs, "wait", nothing)
    monkeypatch.setattr(runs.run_api, "runs_approve", nothing)
    monkeypatch.setattr(runs, "audit", SimpleNamespace(record=record))
    monkeypatch.setattr(runs, "Session", Db)
    at = SimpleNamespace(space=SimpleNamespace(id=one), who=SimpleNamespace(name="web"))
    call = runs.approve_run(uuid.uuid4(), one, ApprovalIn(decision="accept"), at)
    if late:
        with pytest.raises(ApiError, match="too late"):
            asyncio.run(call)
    else:
        assert asyncio.run(call)["decision"] == "accept"
    assert seen == ["late" if late else "ok"]
