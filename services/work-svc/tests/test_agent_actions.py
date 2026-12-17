"""Agents do a member's work (R86): run token `by`, the agent AND person Cedar rule, and the RPC wiring.

No database: the session, Cedar and the route functions are faked. The real policies are in test_cedar.py.
"""

import asyncio
import dataclasses
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import agent_actions as aa
from app.main import app
from app.models import Role, TeamRole, UserKind
from app.utils import run_tokens
from doublea_common.jsonrpc import RpcError
from fastapi import HTTPException
from fastapi.testclient import TestClient

WS, AGENT, PERSON = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
TEAM = NS(id=uuid.uuid4(), workspace_id=WS, key="ENG", name="Eng", description=None)
PROJECT = NS(id=uuid.uuid4(), team_id=TEAM.id)
AP = NS(user_id=AGENT, workspace_id=WS, kind=UserKind.agent, role=Role.member)
ME = NS(user_id=PERSON, workspace_id=WS, kind=UserKind.human, role=Role.member)
WRITES = ["teams.create", "projects.create", "issues.create", "issues.update", "tasks.create", "tasks.update"]
READS = ["teams.list", "teams.get", "projects.list", "tasks.list"]


@pytest.fixture(autouse=True)
def agentic(monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    monkeypatch.delenv("SERVICE_RPC_TOKEN", raising=False)


def test_run_token_carries_the_person():
    c = run_tokens.RunClaims(AGENT, WS, uuid.uuid4(), None, None, PERSON)
    assert run_tokens.verify(run_tokens.mint(c)).by == PERSON
    assert run_tokens.verify(run_tokens.mint(dataclasses.replace(c, by=None))).by is None


def call(method: str, **params) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return TestClient(app).post("/rpc", json=body).json()


@pytest.mark.parametrize("flag", ["TRUE", "FALSE"])
@pytest.mark.parametrize("method", WRITES + READS)
def test_new_rpcs_need_a_valid_token(monkeypatch, flag, method):
    monkeypatch.setenv("NON_AGENTIC", flag)
    params = {"teams.create": {"name": "X", "key": "XX"}, "projects.create": {"team_id": "t", "name": "P"},
              "issues.create": {"project_id": "p", "title": "T"}, "issues.update": {"issue_id": "i", "changes": {"title": "T"}},
              "tasks.create": {"issue_id": "i", "title": "T"}, "tasks.update": {"task_id": "t", "changes": {"title": "T"}},
              "teams.get": {"team_id": "t"}, "tasks.list": {"issue_id": "i"}}.get(method, {})  # fmt: skip
    err = call(method, run_token="forged", **params)["error"]
    assert err["code"] == -32003
    assert ("NON_AGENTIC" in err["message"]) == (flag == "TRUE")


def test_unknown_fields_are_refused():
    with pytest.raises(RpcError) as e:
        asyncio.run(aa.agent_issue_update("tok", str(uuid.uuid4()), {"status": "done", "team_id": "x"}))
    assert e.value.code == -32602 and "team_id" in e.value.message
    with pytest.raises(RpcError):
        asyncio.run(aa.agent_task_update("tok", str(uuid.uuid4()), {}))


# ---------- the agent AND person rule, with faked Cedar ----------
class Db:
    """Just enough session: add / flush / get / scalar, and it records what was added."""

    def __init__(self, scalars=()) -> None:
        self.added, self.scalars = [], list(scalars)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def add(self, row) -> None:
        self.added.append(row)

    def add_all(self, rows) -> None:
        self.added += rows

    async def flush(self) -> None:
        for r in self.added:
            if getattr(r, "id", None) is None:
                r.id = uuid.uuid4()

    async def scalar(self, _q):
        return self.scalars.pop(0) if self.scalars else None

    async def get(self, _model, id):
        return NS(id=id, email="x@y", name="X", avatar_url=None, is_platform_admin=False, is_active=True,
                  kind=UserKind.human, agent_key=None)  # fmt: skip


@pytest.fixture
def world(monkeypatch):
    """Cedar answers from `deny`: {(principal user id, action)}. Routes and events are recorded, not run."""
    state = NS(deny=set(), db=Db(), events=[], routes=[], person=ME)

    async def agent(_db, _token):
        return AP, NS(by=PERSON, workspace_id=WS)

    async def person(_db, _uid, _ws):
        return state.person

    async def allowed(_db, p, action, _resource):
        return (p.user_id, action) not in state.deny

    async def commit(_db, p, **kw):
        state.events.append((p.user_id, kw["entity"], kw["action"]))

    async def create_issue(body, p, db):
        state.routes.append(("create_issue", p.user_id, body))
        return NS(model_dump=lambda **_: {"title": body.title}, labels=[])

    async def team(_db, _p, _id, lock=False):
        return TEAM

    async def project(_db, _p, _id):
        return PROJECT, TEAM

    monkeypatch.setattr(aa, "SessionLocal", lambda: state.db)
    monkeypatch.setattr(aa, "_agent", agent)
    monkeypatch.setattr(aa, "for_person", person)
    monkeypatch.setattr(aa.authz, "allowed", allowed)
    monkeypatch.setattr(aa.authz, "workspace", lambda ws: {"uid": ws})
    monkeypatch.setattr(aa.authz, "project", lambda pr, t: {"uid": pr.id})
    monkeypatch.setattr(aa.events, "commit", commit)
    monkeypatch.setattr(aa.access, "team", team)
    monkeypatch.setattr(aa.access, "project", project)
    monkeypatch.setattr(aa.issues, "create_issue", create_issue)
    return state


def new_issue() -> dict:
    return asyncio.run(aa.agent_issue_create("tok", str(PROJECT.id), "Login page"))


def test_issue_create_runs_the_route_as_the_agent(world):
    assert new_issue() == {"title": "Login page", "labels": []}
    (name, actor, body), = world.routes  # fmt: skip
    assert (name, actor, body.project_id) == ("create_issue", AGENT, PROJECT.id)


@pytest.mark.parametrize(
    "who,msg", [(AGENT, "for the agent"), (PERSON, "for the person who started this run")]
)
def test_either_refusal_stops_the_write(world, who, msg):
    world.deny = {(who, "issue.create")}
    with pytest.raises(RpcError) as e:
        new_issue()
    assert e.value.code == -32003 and msg in e.value.message
    assert world.routes == []


def test_a_person_who_left_stops_every_write(world):
    world.person = None
    with pytest.raises(RpcError, match="nobody"):
        new_issue()
    assert world.routes == []


def test_route_errors_become_rpc_errors(world, monkeypatch):
    async def gone(*_a, **_k):
        raise HTTPException(422, "iteration is closed")

    monkeypatch.setattr(aa.issues, "create_issue", gone)
    with pytest.raises(RpcError) as e:
        new_issue()
    assert (e.value.code, e.value.message) == (-32602, "iteration is closed")


def test_team_create_person_owns_agent_joins(world):
    out = asyncio.run(aa.agent_team_create("tok", "Mobile", "mob"))
    roles = {(m.user_id, m.role) for m in world.db.added if hasattr(m, "role")}
    assert roles == {(PERSON, TeamRole.owner), (AGENT, TeamRole.member)}
    assert out["key"] == "MOB" and out["owner_id"] == str(PERSON)
    assert world.events == [(AGENT, "team", "created"), (AGENT, "team_member", "updated"),
                            (AGENT, "team_member", "updated")]  # fmt: skip


def test_team_create_refused_for_the_person(world):
    world.deny = {(PERSON, "team.create")}
    with pytest.raises(RpcError, match="person"):
        asyncio.run(aa.agent_team_create("tok", "Mobile", "MOB"))
    assert world.db.added == [] and world.events == []


def test_team_key_taken_is_a_conflict(world):
    world.db.scalars = [uuid.uuid4()]
    with pytest.raises(RpcError) as e:
        asyncio.run(aa.agent_team_create("tok", "Mobile", "MOB"))
    assert e.value.code == -32009


def test_bad_team_key_is_invalid_params(world):
    with pytest.raises(RpcError) as e:
        asyncio.run(aa.agent_team_create("tok", "Mobile", "m"))
    assert e.value.code == -32602 and "key" in e.value.message
