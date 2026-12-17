"""Agent create/update rules (R46, R32) and private chats, with the db and oce-svc faked."""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import agent_proposals, agent_runs, agentic, agents
from app.models import UserKind
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

WS, ME, OTHER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
ENG, OPS, DES = (NS(id=uuid.uuid4(), key=k, workspace_id=WS) for k in ("ENG", "OPS", "DES"))
ELSEWHERE = NS(id=uuid.uuid4(), key="XYZ", workspace_id=uuid.uuid4())
P = NS(user_id=ME, workspace_id=WS)


class Db:
    """db.scalar answers in order; flush can fail like a unique index would."""

    def __init__(self, *answers, fail_flush: bool = False) -> None:
        self.answers, self.fail_flush = list(answers), fail_flush
        self.added, self.rolled_back = [], False

    async def scalar(self, _q):
        return self.answers.pop(0)

    def add(self, row) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        if self.fail_flush:
            raise IntegrityError("insert", {}, Exception("duplicate key"))

    async def rollback(self) -> None:
        self.rolled_back = True


@pytest.fixture
def owner_of(monkeypatch):
    """Cedar faked: agent.manage for admins; agent.create on the teams in `owned`."""
    state = {"admin": False, "owned": set()}

    async def allowed(_db, _p, action, resource):
        return state["admin"] if action == "agent.manage" else resource in state["owned"]

    async def check(db, p, action, resource):
        if not await allowed(db, p, action, resource):
            raise HTTPException(403, f"Cedar denied '{action}'")

    monkeypatch.setattr(agents.authz, "allowed", allowed)
    monkeypatch.setattr(agents.authz, "check", check)
    monkeypatch.setattr(agents.authz, "workspace", lambda ws: ws)
    monkeypatch.setattr(agents.authz, "team", lambda t: t.key)
    return state


def save(db, u, teams, current):
    return asyncio.run(agents.may_save(db, P, WS, teams, u, current))


def test_owner_may_keep_a_team_they_do_not_own(owner_of):
    owner_of["owned"] = {"ENG"}
    u = NS(created_by=ME, is_active=True, agent_key="rev")
    assert save(None, u, [ENG, DES], [ENG, DES]) == []  # DES came back from the form unchanged: fine
    with pytest.raises(HTTPException) as e:  # adding a team they do not own: no
        save(None, u, [ENG, DES], [ENG])
    assert e.value.status_code == 403


def test_owner_needs_one_of_their_teams_and_their_own_agent(owner_of):
    owner_of["owned"] = {"ENG"}
    with pytest.raises(HTTPException):  # an agent left only on teams they do not own
        save(None, NS(created_by=ME, is_active=True, agent_key="rev"), [DES], [DES])
    with pytest.raises(HTTPException):  # someone else's agent
        save(None, NS(created_by=OTHER, is_active=True, agent_key="rev"), [ENG], [ENG])
    with pytest.raises(HTTPException):  # no team: admins only
        save(None, None, [], [])
    assert save(None, None, [ENG], []) == [ENG]


def test_adding_a_team_does_not_win_back_an_agent_left_on_others_teams(owner_of):
    """can_edit is false for it (none of its teams is the caller's), so PUT must refuse too."""
    owner_of["owned"] = {"ENG"}
    with pytest.raises(HTTPException) as e:
        save(None, NS(created_by=ME, is_active=True, agent_key="rev"), [ENG, DES], [DES])
    assert e.value.status_code == 403


def test_only_an_admin_brings_back_a_disabled_agent(owner_of):
    owner_of["owned"] = {"ENG"}
    off = NS(created_by=ME, is_active=False, agent_key="rev")
    with pytest.raises(HTTPException) as e:
        save(None, off, [ENG], [ENG])
    assert e.value.status_code == 409
    owner_of["admin"] = True
    assert save(None, off, [ENG], [ENG]) == []


def test_a_key_from_another_workspace_is_taken(owner_of, monkeypatch):
    async def in_ws(*_):
        return WS

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    theirs = NS(id=uuid.uuid4(), kind=UserKind.agent, agent_key="planner")
    body = agents.AgentIn(key="planner", name="Planner", description="plans", team_ids=[])
    with pytest.raises(HTTPException) as e:  # the user row exists, but is not a member here
        asyncio.run(agents.save_agent(body, P, Db(theirs, None)))
    assert e.value.status_code == 409 and "taken" in e.value.detail


def test_an_agent_lives_in_the_workspace_that_made_it():
    """Its first membership is its home: an invite into another workspace later gives that one no control."""
    rev = NS(id=uuid.uuid4(), agent_key="rev")
    assert asyncio.run(agents.at_home(Db(WS), rev, WS))
    assert not asyncio.run(agents.at_home(Db(uuid.uuid4()), rev, WS))
    assert asyncio.run(agents.at_home(Db(), NS(id=uuid.uuid4(), agent_key="orchestrator"), WS))
    with pytest.raises(HTTPException) as e:  # a member here by invite, but at home elsewhere
        asyncio.run(agents.find(Db(rev, uuid.uuid4()), WS, "rev"))
    assert e.value.status_code == 404


def test_a_new_key_is_reserved_before_the_registry_is_written(owner_of, monkeypatch):
    """Two creates of one new key: the one that loses the unique index gets 409 and never writes oce-svc."""
    owner_of["admin"] = True
    calls = []

    async def in_ws(*_):
        return WS

    async def oce(method, _params):
        calls.append(method)

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "oce", oce)
    db = Db(None, fail_flush=True)
    body = agents.AgentIn(key="reviewer", name="Reviewer", description="reviews", team_ids=[])
    with pytest.raises(HTTPException) as e:
        asyncio.run(agents._save(db, P, body))
    assert e.value.status_code == 409 and db.rolled_back and calls == []


@pytest.fixture
def proposal_env(owner_of, monkeypatch):
    teams = {t.id: t for t in (ENG, DES, ELSEWHERE)}
    prop = {"workspace_id": str(WS), "key": "rev", "name": "Rev", "team_ids": []}

    async def in_ws(*_):
        return WS

    async def oce(method, _params):
        return prop if method == "agent_proposals.get" else None

    async def team(_db, _p, tid):
        if tid not in teams:
            raise HTTPException(404, "team not found")
        return teams[tid]

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "oce", oce)
    monkeypatch.setattr(agents.access, "team", team)
    return prop


def test_a_proposal_with_bad_teams_cannot_be_accepted_but_can_be_rejected(owner_of, proposal_env):
    proposal_env["team_ids"] = [str(ENG.id), "ENG", str(ELSEWHERE.id), str(uuid.uuid4())]
    owner_of["admin"] = True
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals._proposal(None, P, uuid.uuid4(), accept=True))
    assert e.value.status_code == 422
    _, _, teams = asyncio.run(agent_proposals._proposal(None, P, uuid.uuid4(), accept=False))
    assert teams == [ENG]
    owner_of["admin"], owner_of["owned"] = False, {"ENG"}  # an owner rejects one that names their team
    assert asyncio.run(agent_proposals._proposal(None, P, uuid.uuid4(), accept=False))[2] == [ENG]
    proposal_env["team_ids"] = ["ENG"]  # ...but not one that names none of them
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals._proposal(None, P, uuid.uuid4(), accept=False))
    assert e.value.status_code == 403


def test_accept_marks_the_proposal_before_saving_so_a_failure_can_be_retried(monkeypatch):
    steps = []
    agent = NS(id=uuid.uuid4(), agent_key="rev")

    async def proposal(*_, **__):
        return WS, {"key": "rev", "name": "Rev"}, [ENG]

    async def save(_db, _p, _body, **_):
        steps.append("save")
        return agents.Saved(WS, agent, None, fresh=True)

    async def oce(method, _params):
        steps.append(method)
        raise HTTPException(503, "oce-svc unreachable")

    async def out(*_, **__):
        steps.append("out")

    async def commit(*_, **__):
        steps.append("commit")

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    monkeypatch.setattr(agents, "_save", save)
    monkeypatch.setattr(agents, "_out", out)
    monkeypatch.setattr(agents, "oce", oce)
    monkeypatch.setattr(agents.events, "commit", commit)
    with pytest.raises(HTTPException):
        asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(None)))
    # never committed: the request rolls back, and oce-svc is asked to take the new agent out again (R90)
    assert steps == ["save", "out", "agent_proposals.decide", "agents.disable"]


def test_accept_finishes_an_accepted_proposal_with_no_agent_and_refuses_decided_ones(monkeypatch):
    steps, prop = [], {"key": "rev", "name": "Rev", "status": "accepted"}

    async def proposal(*_, **__):
        return WS, prop, [ENG]

    async def save(_db, _p, _body, **_):
        steps.append("save")
        return agents.Saved(WS, NS(id=uuid.uuid4(), agent_key="rev"), None, fresh=True)

    async def record(*args, **__):
        steps.append(args[0] if args and isinstance(args[0], str) else "step")

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    monkeypatch.setattr(agents, "_save", save)
    monkeypatch.setattr(agents, "_out", record)
    monkeypatch.setattr(agents, "oce", record)
    monkeypatch.setattr(agents.events, "commit", record)
    asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(None)))  # its commit failed last time
    assert "agent_proposals.decide" not in steps and steps[-1] == "step"
    prop["status"] = "rejected"
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(None)))
    assert e.value.status_code == 409


def test_accepting_a_proposal_never_replaces_an_agent(monkeypatch):
    async def proposal(*_, **__):
        return WS, {"key": "planner", "name": "Planner"}, [ENG]

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(uuid.uuid4())))
    assert e.value.status_code == 409


def test_chats_without_an_issue_are_private(monkeypatch):
    """oce-svc drops other people's private chats (viewer) before its page limit; work-svc drops issue runs the
    caller cannot read and reads more pages until it has enough."""
    rows = (
        [{"id": f"theirs-{n}", "trigger": {"by": str(OTHER)}} for n in range(150)]
        + [{"id": f"issue-hidden-{n}", "trigger": {"by": str(OTHER), "issue_id": "i1"}} for n in range(120)]
        + [
            {"id": "mine", "trigger": {"by": str(ME)}},
            {"id": "issue-ok", "trigger": {"by": str(OTHER), "issue_id": "i2"}},
        ]
    )
    manager, reads = {"on": False}, []

    async def in_ws(*_):
        return WS

    async def oce(_method, params):
        viewer = params.get("viewer")
        seen = [r for r in rows if not viewer or r["trigger"].get("issue_id") or r["trigger"]["by"] == viewer]
        return seen[params["offset"] : params["offset"] + params["limit"]]

    async def is_admin(*_):
        return manager["on"]

    async def can_read(_db, _p, run):
        reads.append(run["trigger"]["issue_id"])
        return run["trigger"]["issue_id"] == "i2"

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "oce", oce)
    monkeypatch.setattr(agents, "is_admin", is_admin)
    monkeypatch.setattr(agent_runs, "_can_read", can_read)
    ids = lambda: [r["id"] for r in asyncio.run(agent_runs.list_runs(p=P, db=None))]  # noqa: E731
    assert ids() == ["mine", "issue-ok"]
    assert sorted(set(reads)) == ["i1", "i2"] and len(reads) == 2  # one check per issue, not per run
    manager["on"] = True
    assert [i.split("-")[0] for i in ids()] == ["theirs"] * 50  # managers see every chat


def test_run_list_reads_more_pages_dedups_and_stops_after_five(monkeypatch):
    rows = [{"id": f"h{n}", "trigger": {"issue_id": "hidden"}} for n in range(250)] + [
        {"id": "mine", "trigger": {"by": str(ME)}}
    ]
    offsets = []

    async def in_ws(*_):
        return WS

    async def oce(_method, params):
        offsets.append(params["offset"])
        page = rows[params["offset"] : params["offset"] + params["limit"]]
        return page[-1:] + page if params["offset"] else page  # a new run shifted one row onto this page

    async def no(*_):
        return False

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "oce", oce)
    monkeypatch.setattr(agents, "is_admin", no)
    monkeypatch.setattr(agent_runs, "_can_read", no)
    got = asyncio.run(agent_runs.list_runs(p=P, db=None))
    assert [r["id"] for r in got] == ["mine"] and offsets == [0, 200]
    rows[:] = [{"id": f"h{n}", "trigger": {"issue_id": "hidden"}} for n in range(1500)]
    offsets.clear()
    assert asyncio.run(agent_runs.list_runs(p=P, db=None)) == [] and offsets == [0, 200, 400, 600, 800]


def test_chat_sends_the_run_id_first_and_passes_keep_alives(monkeypatch):
    run_id = str(uuid.uuid4())

    async def start_run(*_):
        return {"run_id": run_id}

    async def relay(_rid):
        yield b": ping\n\n"
        yield b'event: delta\ndata: {"text": "hi"}\n\n'
        yield b'event: run.finished\ndata: {"status": "succeeded"}\n\n'

    monkeypatch.setattr(agentic, "start_run", start_run)
    monkeypatch.setattr(agentic, "relay", relay)
    body = agentic.ChatIn(message="hello", agent_key="assistant", conversation_id="c1")
    resp = asyncio.run(agentic.chat(body, P, None))

    async def collect():
        return [c if isinstance(c, bytes) else c.encode() async for c in resp.body_iterator]

    frames = asyncio.run(collect())
    assert frames[0].startswith(b"event: started") and run_id.encode() in frames[0]
    assert frames[1] == b": ping\n\n"
    assert json.loads(frames[2].split(b"data: ")[1]) == "hi"
    assert frames[3].startswith(b"event: done")
