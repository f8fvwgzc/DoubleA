"""R89: no agent is built in. A route that gets no agent key picks the workspace's first agent that fits, or answers
409 "create an agent first". The db and oce-svc are faked."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import agent_chats, agent_pick, agent_proposals, agentic, agents, chat_turn
from app.features import codex_threads as ct
from app.schemas import ChatIn
from fastapi import HTTPException

WS, ME = uuid.uuid4(), uuid.uuid4()
P = NS(user_id=ME, workspace_id=WS)
TEAM = NS(id=uuid.uuid4(), workspace_id=WS)
ISSUE = NS(id=uuid.uuid4(), identifier="ENG-7", title="Login", description="", project_id=None)
TASK = NS(id=uuid.uuid4(), identifier="ENG-7.2", title="Login form", description="Email + password")
HARNESS = [
    {"key": "chat-safe", "runner": "oce", "output": "text"},
    {"key": "plan-json", "runner": "oce", "output": "json"},
    {"key": "code-sandboxed", "runner": "codex", "output": "text"},
]


class Db:
    """`execute` answers the workspace's active agent users, oldest first (the order the query asks for)."""

    def __init__(self, *keys: str) -> None:
        self.users = [NS(id=uuid.uuid4(), agent_key=k) for k in keys]
        self.queries, self.added = [], []

    async def execute(self, q):
        self.queries.append(str(q))
        return NS(scalars=lambda: self.users)

    def add(self, row) -> None:
        self.added.append(row)

    async def flush(self) -> None: ...


@pytest.fixture
def oce(monkeypatch):
    """Fake oce-svc registry: `agents` maps key -> harness key (or a full row); every agent is at home."""
    world = NS(calls=[], agents={}, away=set(), asked={})

    async def fake(method, params):
        world.calls.append(method)
        world.asked[method] = params
        if method == "agents.list":
            return [
                {"key": k, "status": "active"} | (v if isinstance(v, dict) else {"harness_key": v})
                for k, v in world.agents.items()
            ]
        if method == "harness.list":
            return HARNESS
        if method == "runs.wait":
            return {"status": "succeeded", "result": {"tasks": [{"title": "Write the form"}]}}
        raise AssertionError(method)

    async def at_home(_db, u, _ws):
        return u.agent_key not in world.away

    monkeypatch.setattr(agents, "oce", fake)
    monkeypatch.setattr(agents, "at_home", at_home)
    return world


def pick(db, purpose, key=None):
    return asyncio.run(agent_pick.pick(db, WS, purpose, key))


def refused(db, purpose) -> str:
    with pytest.raises(HTTPException) as e:
        pick(db, purpose)
    assert e.value.status_code == 409
    return e.value.detail


# ---------- pick ----------
def test_a_given_key_is_returned_without_asking_anyone(oce):
    assert pick(None, "chat", "helper") == "helper"  # db None: not even a query
    assert pick(None, "code", "no-such-agent") == "no-such-agent", "the caller's agents.find answers 404"
    assert oce.calls == []


def test_no_agent_means_409_create_one_first(oce):
    for purpose in ("chat", "propose", "code"):
        assert refused(Db(), purpose) == "No agent yet: create one in Organization settings → Agents"
    assert oce.calls == [], "nothing to look up in oce-svc"


def test_the_query_takes_active_agents_oldest_first(oce):
    db = Db("helper")
    oce.agents = {"helper": "chat-safe"}
    assert pick(db, "chat") == "helper"
    q = db.queries[0]
    assert "is_active" in q and "agent_key IS NOT NULL" in q and "workspace_id" in q
    assert q.split("ORDER BY")[1].split(",")[0].strip().endswith("users.created_at")


def test_chat_skips_a_codex_agent(oce):
    oce.agents = {"dev": "code-sandboxed", "helper": "chat-safe"}
    assert pick(Db("dev", "helper"), "chat") == "helper"
    assert pick(Db("dev", "helper"), "propose") == "helper"
    oce.agents = {"dev": "code-sandboxed"}
    where = "create one with a chat or plan harness in Organization settings → Agents"
    assert refused(Db("dev"), "chat") == f"No agent can chat yet: {where}"
    assert refused(Db("dev"), "propose") == f"No agent can propose tasks yet: {where}"


def test_propose_prefers_json_and_chat_prefers_text(oce):
    oce.agents = {"plan": "plan-json", "helper": "chat-safe", "dev": "code-sandboxed"}
    assert pick(Db("helper", "plan", "dev"), "propose") == "plan"
    assert pick(Db("plan", "helper", "dev"), "chat") == "helper"
    assert pick(Db("dev", "helper"), "propose") == "helper", "no json harness: the first agent that fits"
    assert pick(Db("dev", "plan"), "chat") == "plan"


def test_code_prefers_codex_and_falls_back_to_any_agent(oce):
    oce.agents = {"helper": "chat-safe", "dev": "code-sandboxed", "plan": "plan-json"}
    assert pick(Db("helper", "dev", "plan"), "code") == "dev"
    assert pick(Db("plan", "helper"), "code") == "plan", "a code run uses the code harness anyway"


def test_a_disabled_or_unknown_agent_is_skipped(oce):
    oce.agents = {"off": {"harness_key": "chat-safe", "status": "disabled"}, "helper": "chat-safe"}
    assert pick(Db("ghost", "off", "helper"), "chat") == "helper"  # ghost: no registry row
    assert pick(Db("ghost", "off", "helper"), "code") == "helper"
    assert refused(Db("ghost", "off"), "chat").startswith("No agent yet")
    oce.agents = {"guest": "chat-safe", "odd": "gone-harness"}
    oce.away = {"guest"}  # a member here, but at home in another workspace
    assert pick(Db("guest", "odd"), "chat") == "odd", "an unknown harness is not a Codex one"
    assert refused(Db("guest"), "chat").startswith("No agent yet")


# ---------- design: the agent that may design new agents (R32, R90) ----------
NO_DESIGNER = "No agent may design agents yet: tick 'May design new agents' on an agent"
MAY = {"harness_key": "chat-safe", "can_propose_agents": True}


def test_the_designer_is_the_oldest_agent_with_the_flag(oce):
    oce.agents = {"helper": "chat-safe", "lead": MAY, "second": MAY}
    assert pick(Db("helper", "lead", "second"), "design") == "lead"
    assert pick(Db("second", "helper", "lead"), "design") == "second", "oldest first, as the query orders"
    assert oce.asked["agents.list"] == {"workspace_id": str(WS)}, "only this workspace's registry rows"


def test_no_designer_is_409_with_one_text(oce):
    oce.agents = {"helper": "chat-safe", "plan": {"harness_key": "plan-json", "can_propose_agents": False}}
    assert refused(Db("helper", "plan"), "design") == NO_DESIGNER  # nobody has the flag
    assert refused(Db("ghost"), "design") == NO_DESIGNER  # no registry row
    oce.calls.clear()
    assert refused(Db(), "design") == NO_DESIGNER  # no agent at all
    assert oce.calls == [], "nothing to look up in oce-svc"


def test_the_designer_skips_a_disabled_or_codex_only_agent(oce):
    oce.agents = {
        "off": MAY | {"status": "disabled"},  # disabled in oce-svc
        "dev": {"harness_key": "code-sandboxed", "can_propose_agents": True},  # Codex only: it cannot chat
        "guest": MAY,  # a member here, at home in another workspace
        "lead": MAY,
    }
    oce.away = {"guest"}
    assert pick(Db("off", "dev", "guest", "lead"), "design") == "lead"
    assert refused(Db("off", "dev", "guest"), "design") == NO_DESIGNER
    assert pick(None, "design", "dev") == "dev", "a key the caller names is never replaced"


def test_the_designer_route(oce, monkeypatch):
    checks = []

    async def in_ws(_db, _p, action):
        checks.append(action)
        return WS

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    oce.agents = {"helper": "chat-safe", "lead": MAY}
    out = asyncio.run(agent_proposals.designer(P, Db("helper", "lead")))
    assert out.model_dump() == {"agent_key": "lead"} and checks == ["agent.use"]
    oce.agents = {"helper": "chat-safe"}
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals.designer(P, Db("helper")))
    assert e.value.status_code == 409 and e.value.detail == NO_DESIGNER
    paths = {r.path: r.methods for r in agents.router.routes}
    assert paths["/api/v1/agentic/agent-proposals/designer"] == {
        "GET"
    }, "on the agents router (NON_AGENTIC gate)"


# ---------- the routes use it when no key is sent ----------
@pytest.fixture
def started(monkeypatch):
    got = []

    async def start_run(db, p, body, issue_input=None, thread=None):
        got.append(body)
        return {"run_id": "r1", "number": 1, "stream": "/api/v1/agentic/runs/r1/stream"}

    async def ok(*_):
        return NS(id=uuid.uuid4())

    async def issue(*_):
        return ISSUE, TEAM

    async def task(*_):
        return TASK, ISSUE, TEAM

    async def ctx(*_):
        return {}

    for mod in (agentic, ct):
        monkeypatch.setattr(mod, "start_run", start_run)
        monkeypatch.setattr(mod.authz, "check", ok)
    monkeypatch.setattr(agentic.access, "issue", issue)
    monkeypatch.setattr(agentic.access, "task", task)
    monkeypatch.setattr(agentic, "_issue_ctx", ctx)
    monkeypatch.setattr(agents, "as_principal", ok)
    return got


def test_propose_tasks_uses_the_picked_agent(oce, started):
    oce.agents = {"helper": "chat-safe", "plan": "plan-json"}
    out = asyncio.run(agentic.propose_tasks(ISSUE.id, None, P, Db("helper", "plan")))
    assert started[0].agent_key == "plan" and started[0].kind == "propose"
    assert out.agent_key == "plan" and [t.title for t in out.tasks] == ["Write the form"]
    out = asyncio.run(agentic.propose_tasks(ISSUE.id, "helper", P, None))  # a key that is sent still wins
    assert out.agent_key == started[1].agent_key == "helper"
    with pytest.raises(HTTPException) as e:
        asyncio.run(agentic.propose_tasks(ISSUE.id, None, P, Db()))
    assert e.value.status_code == 409 and len(started) == 2


def test_execute_task_uses_the_picked_agent(oce, started, monkeypatch):
    found = []

    async def find(_db, _ws, key):
        found.append(key)
        return NS(id=uuid.uuid4())

    monkeypatch.setattr(agents, "find", find)
    oce.agents = {"helper": "chat-safe", "dev": "code-sandboxed"}
    asyncio.run(agentic.execute_task(TASK.id, None, None, P, Db("helper", "dev")))
    assert started[0].agent_key == "dev" and started[0].kind == "code" and found == ["dev"]
    asyncio.run(agentic.execute_task(TASK.id, "helper", None, P, None))
    assert started[1].agent_key == "helper"


def test_a_first_codex_thread_message_uses_the_picked_agent(oce, started, monkeypatch):
    async def no_runs(*_):
        return []

    async def no_repo(*_):
        return None

    monkeypatch.setattr(ct, "_runs", no_runs)
    monkeypatch.setattr(ct, "team_repository", no_repo)
    oce.agents = {"helper": "chat-safe", "dev": "code-sandboxed"}
    out = asyncio.run(ct.send(Db("helper", "dev"), P, ISSUE, TEAM, TASK, "start"))
    assert out.mode == "start" and started[0].agent_key == "dev"


@pytest.fixture
def chats(monkeypatch):
    """A workspace, and chats that are made (or found) without a database."""
    made = NS(id=uuid.uuid4(), workspace_id=WS, user_id=ME, number=1, title="", agent_key="", model=None, effort=None,
              skills=[], approval="ask", scope={}, issue_id=None, task_id=None)  # fmt: skip

    async def in_ws(*_):
        return WS

    async def new_chat(_db, _p, _ws, title, key):
        made.title, made.agent_key = title, key
        return made

    async def owned(*_, **__):
        return made

    async def find(*_):
        raise AssertionError("no key was sent: nothing to check")

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agent_chats, "new_chat", new_chat)
    monkeypatch.setattr(agent_chats, "owned", owned)
    return made


def test_a_new_chat_uses_the_picked_agent(oce, chats):
    oce.agents = {"dev": "code-sandboxed", "helper": "chat-safe"}
    turn = asyncio.run(chat_turn.prepare(Db("dev", "helper"), P, ChatIn(message="Hello")))
    assert turn.new and chats.agent_key == "helper" and turn.run_in.agent_key == "helper"
    old = ChatIn(message="Hello", conversation_id="c1")  # the old sidebar path picks too
    assert asyncio.run(chat_turn.prepare(Db("dev", "helper"), P, old)).run_in.agent_key == "helper"
    with pytest.raises(HTTPException) as e:
        asyncio.run(chat_turn.prepare(Db(), P, ChatIn(message="Hello")))
    assert e.value.status_code == 409 and e.value.detail.startswith("No agent yet")


def test_an_existing_chat_keeps_its_agent(oce, chats):
    chats.agent_key = "plan"
    turn = asyncio.run(chat_turn.prepare(Db("helper", "plan"), P, ChatIn(message="More", chat_id=chats.id)))
    assert not turn.new and turn.run_in.agent_key == "plan" and oce.calls == []


def test_a_chat_whose_agent_is_gone_picks_again(oce, chats):
    chats.agent_key, oce.agents = "plan", {"dev": "code-sandboxed", "helper": "chat-safe"}
    db = Db("dev", "helper")  # `plan` was disabled or removed: it is not among the active agents
    turn = asyncio.run(chat_turn.prepare(db, P, ChatIn(message="More", chat_id=chats.id)))
    assert turn.run_in.agent_key == "helper" and chats.agent_key == "helper", "picked and saved on the chat"


def test_usable_and_every_agent_disabled(oce):
    assert asyncio.run(agent_pick.usable(Db("helper"), WS, "helper"))
    assert not asyncio.run(agent_pick.usable(Db("helper"), WS, "plan"))
    assert not asyncio.run(agent_pick.usable(None, WS, None))  # no key: not even a query

    class Off(Db):
        async def execute(self, q):
            self.queries.append(q.compile(compile_kwargs={"literal_binds": True}).string)
            return NS(scalars=lambda: [] if "is_active IS true" in self.queries[-1] else self.users)

    db = Off("helper")
    assert (
        refused(db, "chat")
        == "Every agent is disabled: enable one or create one in Organization settings → Agents"
    )
    assert "kind = 'agent'" in db.queries[0] and "agent_key != 'orchestrator'" in db.queries[0]
    assert oce.calls == []


def test_propose_checks_cedar_before_it_picks(oce, started, monkeypatch):
    async def denied(*_):
        raise HTTPException(403, "Cedar denied 'agent.use'")

    monkeypatch.setattr(agentic.authz, "check", denied)
    with pytest.raises(HTTPException) as e:
        asyncio.run(agentic.propose_tasks(ISSUE.id, None, P, Db("helper")))
    assert e.value.status_code == 403 and oce.calls == [] and started == [], "a refused caller learns nothing"


def test_accept_tasks_uses_the_picked_agent(oce, started, monkeypatch):
    found = []

    async def find(_db, _ws, key):
        found.append(key)
        raise HTTPException(418, "stop here: the rest needs a database")

    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agentic.access, "estimate_options", lambda _t: [])
    oce.agents = {"helper": "chat-safe", "plan": "plan-json"}
    body = agentic.AcceptProposalsIn(tasks=[])
    with pytest.raises(HTTPException):
        asyncio.run(agentic.accept_tasks(ISSUE.id, body, P, Db("helper", "plan")))
    with pytest.raises(HTTPException):
        asyncio.run(
            agentic.accept_tasks(ISSUE.id, agentic.AcceptProposalsIn(agent_key="helper", tasks=[]), P, None)
        )
    assert found == ["plan", "helper"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(agentic.accept_tasks(ISSUE.id, body, P, Db()))
    assert e.value.status_code == 409
