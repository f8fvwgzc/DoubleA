"""R87 Codex task threads: assigning a code agent starts work on the task's thread; a message steers the live run or
resumes the thread; only people (not agents) start runs by assigning; NON_AGENTIC hides it all."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.db import get_db
from app.features import codex_threads as ct
from app.middleware.principal import current
from app.models import Status, UserKind
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

WS, ME, CODER, OTHER = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
P = NS(user_id=ME, workspace_id=WS, kind=UserKind.human)
TEAM = NS(id=uuid.uuid4(), workspace_id=WS)
ISSUE = NS(
    id=uuid.uuid4(),
    identifier="ENG-7",
    title="Login",
    description="Make it work",
    assignee_id=None,
    project_id=uuid.uuid4(),
    team_id=TEAM.id,
)
TASK = NS(id=uuid.uuid4(), identifier="ENG-7.2", title="Login form", description="Email + password",
          assignee_id=None, number=2, status=Status.backlog)  # fmt: skip


def run_row(n: int, status: str, msg: str, **extra) -> dict:
    return {"id": f"r{n}", "number": n, "agent_key": "coder", "status": status, "input": {"message": msg},
            "output": f"out {n}", "trigger": {"by": str(ME), "repository_id": extra.pop("repo", None)},
            "result": extra.pop("result", {}), "created_at": f"2026-12-17T0{n}:00:00Z", **extra}  # fmt: skip


@pytest.fixture(autouse=True)
def agentic(monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")  # unset means non-agentic (the safe default)


@pytest.fixture
def oce(monkeypatch):
    """Fake oce-svc: `rows` is the thread's runs, newest first (as runs.list returns them)."""
    calls, state = [], {"rows": []}

    async def fake(method, params):
        calls.append((method, params))
        if method == "runs.list":
            return state["rows"]
        if method == "runs.message":
            return {"run_id": params["run_id"], "sent": "message"}
        if method == "agents.get":
            return {"key": params["key"], "harness_key": "code-sandboxed" if params["key"] == "coder" else "chat-safe",
                    "status": "active"}  # fmt: skip
        if method == "harness.list":
            return [{"key": "code-sandboxed", "runner": "codex"}, {"key": "chat-safe", "runner": "oce"}]
        raise AssertionError(method)

    async def allowed(*_):
        return None

    monkeypatch.setattr(ct.agents, "oce", fake)
    monkeypatch.setattr(ct.authz, "check", allowed)
    return NS(calls=calls, state=state)


@pytest.fixture
def started(monkeypatch):
    got = []

    async def start_run(db, p, body, issue_input=None, thread=None):
        got.append((body, thread))
        return {"run_id": "new", "number": 9, "stream": "/api/v1/agentic/runs/new/stream"}

    async def repo(db, t):
        return uuid.UUID(int=7)

    monkeypatch.setattr(ct, "start_run", start_run)
    monkeypatch.setattr(ct, "team_repository", repo)
    return got


def test_message_steers_the_live_run(oce, started):
    oce.state["rows"] = [run_row(2, "running", "go"), run_row(1, "succeeded", "first")]
    out = asyncio.run(ct.send(None, P, ISSUE, TEAM, TASK, "use bcrypt"))
    assert out.mode == "steer" and out.run_id == "r2" and not started
    assert ("runs.message", {"run_id": "r2", "text": "use bcrypt", "by": str(ME)}) in oce.calls


def test_message_after_the_run_resumes_the_same_thread(oce, started, monkeypatch):
    async def usable(_db, _ws, key):
        return key == "coder"

    monkeypatch.setattr(ct.agent_pick, "usable", usable)
    repo = str(uuid.uuid4())
    oce.state["rows"] = [run_row(1, "succeeded", "first", repo=repo)]
    out = asyncio.run(ct.send(None, P, ISSUE, TEAM, TASK, "now add tests", "someone-else"))
    body, thread = started[0]
    assert out.mode == "start" and out.run_id == "new"
    assert thread == (TASK.id, "ENG-7.2"), "the run lands on the task's thread"
    assert body.kind == "code" and body.message == "now add tests" and body.task_id == TASK.id
    assert body.agent_key == "coder", "the thread keeps its agent"
    assert str(body.repository_id) == repo, "and its repository"


def test_a_thread_whose_agent_is_gone_takes_the_given_agent(oce, started, monkeypatch):
    async def gone(*_):
        return False  # `coder` was disabled or removed after the first run (R89)

    monkeypatch.setattr(ct.agent_pick, "usable", gone)
    oce.state["rows"] = [run_row(1, "succeeded", "first")]
    asyncio.run(ct.send(None, P, ISSUE, TEAM, TASK, "go on", "dev-2"))
    assert started[0][0].agent_key == "dev-2", "not the old agent: every message would end in an error"


def test_first_message_uses_the_team_repository(oce, started):
    asyncio.run(ct.send(None, P, ISSUE, TEAM, None, "start", "coder"))
    body, thread = started[0]
    assert thread == (ISSUE.id, "ENG-7") and body.repository_id == uuid.UUID(int=7) and body.task_id is None


def test_talking_needs_issue_update(oce, monkeypatch):
    async def deny(db, p, action, res):
        raise HTTPException(403, f"Cedar denied '{action}'")

    monkeypatch.setattr(ct.authz, "check", deny)
    with pytest.raises(HTTPException) as e:
        asyncio.run(ct.send(None, P, ISSUE, TEAM, TASK, "hi"))
    assert "issue.update" in e.value.detail


def test_thread_view_is_a_conversation_oldest_first():
    rows = [run_row(2, "waiting", "more", result={}),
            run_row(1, "succeeded", "first", result={"thread": {"branch": "agent/coder/eng-7.2"},
                                                    "pull_request": "https://github.com/o/r/pull/3"})]  # fmt: skip
    out = ct._thread_out(TASK.id, "task", "ENG-7.2", list(reversed(rows)))
    assert [r.message for r in out.runs] == ["first", "more"]
    assert out.live_run_id == "r2" and out.agent_key == "coder"
    assert out.branch == "agent/coder/eng-7.2" and out.pull_request.endswith("/pull/3")


# ---------- assignment hands the work to Codex ----------
class Db:
    def __init__(self, users: dict, tasks=()):
        self.users, self.tasks = users, list(tasks)

    async def get(self, model, key):
        return self.users.get(key)

    async def scalars(self, q):
        return NS(all=lambda: self.tasks)


def users():
    return {CODER: NS(kind=UserKind.agent, agent_key="coder"), OTHER: NS(kind=UserKind.agent, agent_key="assistant"),
            ME: NS(kind=UserKind.human, agent_key=None)}  # fmt: skip


@pytest.fixture
def home(monkeypatch):
    async def find(db, ws, key):
        return NS(id=CODER)

    monkeypatch.setattr(ct.agents, "find", find)


def test_assigning_a_task_to_codex_starts_its_thread(oce, started, home):
    task = NS(**{**vars(TASK), "assignee_id": CODER})
    rid = asyncio.run(ct.on_assigned(Db(users()), P, ISSUE, TEAM, task, None))
    body, thread = started[0]
    assert rid == "new" and thread == (task.id, "ENG-7.2") and body.agent_key == "coder"
    assert body.message.startswith("Task ENG-7.2: Login form") and "Email + password" in body.message


def test_assigning_an_issue_sends_its_tasks(oce, started, home):
    issue = NS(**{**vars(ISSUE), "assignee_id": CODER})
    asyncio.run(ct.on_assigned(Db(users(), [TASK]), P, issue, TEAM, None, OTHER))
    body, thread = started[0]
    assert thread == (issue.id, "ENG-7") and "- ENG-7.2 Login form (Backlog)" in body.message


@pytest.mark.parametrize(
    "case", ["chat agent", "person", "unchanged", "unassigned", "agent did it", "non_agentic"]
)
def test_assignment_starts_nothing_otherwise(oce, started, home, monkeypatch, case):
    assignee = {"chat agent": OTHER, "person": ME, "unchanged": CODER, "unassigned": None}.get(case, CODER)
    old = CODER if case == "unchanged" else None
    p = NS(**{**vars(P), "kind": UserKind.agent}) if case == "agent did it" else P
    if case == "non_agentic":
        monkeypatch.setenv("NON_AGENTIC", "TRUE")
    task = NS(**{**vars(TASK), "assignee_id": assignee})
    assert asyncio.run(ct.on_assigned(Db(users()), p, ISSUE, TEAM, task, old)) is None and not started


def test_a_refused_start_keeps_the_assignment(oce, home, monkeypatch, caplog):
    async def refuse(*_, **__):
        raise HTTPException(403, "Cedar: this agent may not run code in this project")

    monkeypatch.setattr(ct, "start_run", refuse)
    monkeypatch.setattr(ct, "team_repository", lambda *_: asyncio.sleep(0))
    task = NS(**{**vars(TASK), "assignee_id": CODER})
    assert asyncio.run(ct.on_assigned(Db(users()), P, ISSUE, TEAM, task, None)) is None
    assert "did not start a run" in caplog.text


# ---------- NON_AGENTIC ----------
def test_non_agentic_true_refuses_the_thread_routes(monkeypatch):
    app = FastAPI()
    app.include_router(ct.router)
    app.dependency_overrides[current] = lambda: P
    app.dependency_overrides[get_db] = lambda: None
    c = TestClient(app)
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    tid = uuid.uuid4()
    for method, path in (("get", f"/api/v1/agentic/tasks/{tid}/codex-thread"),
                         ("get", f"/api/v1/agentic/issues/{tid}/codex-thread"),
                         ("post", f"/api/v1/agentic/tasks/{tid}/codex-thread/messages"),
                         ("post", f"/api/v1/agentic/issues/{tid}/codex-thread/messages")):  # fmt: skip
        r = getattr(c, method)(path, json={"text": "hi"}) if method == "post" else c.get(path)
        assert r.status_code == 403, (path, r.status_code)
