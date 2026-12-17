"""PUT /agents replaces an agent's teams, but only the ones the caller controls (R46)."""

import asyncio
import uuid
from types import SimpleNamespace as NS

from app.features import agents

ENG, OPS, DES = (NS(id=uuid.uuid4(), key=k) for k in ("ENG", "OPS", "DES"))


class FakeDb:
    def __init__(self, teams) -> None:
        self.rows = [(NS(team=t), t) for t in teams]
        self.deleted: list = []

    async def execute(self, _q):
        return NS(all=lambda: self.rows)

    async def delete(self, row) -> None:
        self.deleted.append(row.team.key)


def run(monkeypatch, admin: bool, owns: set[str], keep: list) -> list[str]:
    async def allowed(_db, _p, action, resource):
        return admin if action == "agent.manage" else resource in owns

    monkeypatch.setattr(agents.authz, "allowed", allowed)
    monkeypatch.setattr(agents.authz, "workspace", lambda ws: ws)
    monkeypatch.setattr(agents.authz, "team", lambda t: t.key)
    db = FakeDb([ENG, OPS, DES])
    asyncio.run(agents._drop_other_teams(db, NS(), uuid.uuid4(), NS(id=uuid.uuid4()), {t.id for t in keep}))
    return db.deleted


def test_admin_drops_every_unticked_team(monkeypatch):
    assert run(monkeypatch, admin=True, owns=set(), keep=[ENG]) == ["OPS", "DES"]


def test_team_owner_drops_only_their_own_teams(monkeypatch):
    # the owner's form shows ENG and OPS only; DES (someone else's) must stay
    assert run(monkeypatch, admin=False, owns={"ENG", "OPS"}, keep=[ENG]) == ["OPS"]


def test_kept_teams_stay(monkeypatch):
    assert run(monkeypatch, admin=True, owns=set(), keep=[ENG, OPS, DES]) == []
