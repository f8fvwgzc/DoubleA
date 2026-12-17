"""R90: saving an agent makes it in three places (work-svc, the oce-svc registry, OpenClaw Enterprise) or in none.
The db, Cedar and oce-svc are faked. Also: the RPC `agents.home`, the admin-only flag, and the conversation prefix
of the public run route (review finding SEC-1)."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import httpx
import pytest
from app.features import agent_proposals, agent_runs, agents, rpc
from app.models import TeamMember, User, WorkspaceMember
from doublea_common.jsonrpc import RpcError
from fastapi import HTTPException

agent_rpc = rpc.agent_rpc  # rpc.py loads it (importing agent_rpc first would be a circular import)
WS, ME = uuid.uuid4(), uuid.uuid4()
P = NS(user_id=ME, workspace_id=WS)
ENG = NS(id=uuid.uuid4(), key="ENG", workspace_id=WS)
OCE_OK = {"key": "rev", "oce": {"state": "stopped", "synced": True, "agent_id": "a1", "namespace_id": "n1"}}


class Db:
    """Writes go to `log` in order, next to the oce-svc calls. `user`: the users row the key already has."""

    def __init__(self, log: list, user=None) -> None:
        self.log, self.user, self.added = log, user, []

    async def scalar(self, q):
        return None if "team_members" in str(q) else self.user  # the agent is on no team yet

    def add(self, row) -> None:
        self.added.append(row)
        self.log.append(f"add {type(row).__name__}")

    async def flush(self) -> None:
        for row in self.added:
            if getattr(row, "id", None) is None:
                row.id = uuid.uuid4()
        self.log.append("flush")

    async def commit(self) -> None:
        self.log.append("commit")


@pytest.fixture
def world(monkeypatch):
    """Cedar says yes to an admin; oce-svc is a fake client behind the real `agents.oce`, so RPC errors are mapped
    as in production. `fail` maps a method to the RpcError it raises; `commit_fails` breaks the commit."""
    w = NS(log=[], calls=[], admin=True, fail={}, upsert=OCE_OK, commit_fails=False)

    async def in_ws(*_):
        return WS

    async def is_admin(*_):
        return w.admin

    async def may_save(_db, _p, _ws, teams, _u, _current):
        return list(teams)

    async def home(*_):
        return True

    async def none(*_):
        return []

    async def nothing(*_):
        return None

    async def team(_db, _p, _tid):
        return ENG

    async def out(_db, u, _ws, _p, admin=None, in_oce=None):
        return NS(key=u.agent_key, oce=in_oce)

    async def commit(db, _p, **kw):
        if w.commit_fails:
            raise RuntimeError("the database went away")
        w.log.append("commit")

    class Client:
        async def call(self, method, params):
            w.log.append(method)
            w.calls.append((method, params))
            if method in w.fail:
                raise w.fail[method]
            return w.upsert if method == "agents.upsert" else {"key": params.get("key")}

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "is_admin", is_admin)
    monkeypatch.setattr(agents, "may_save", may_save)
    monkeypatch.setattr(agents, "at_home", home)
    monkeypatch.setattr(agents, "agent_teams", none)
    monkeypatch.setattr(agents, "_drop_other_teams", nothing)
    monkeypatch.setattr(agents, "_out", out)
    monkeypatch.setattr(agents.access, "team", team)
    monkeypatch.setattr(agents.authz, "check", nothing)
    monkeypatch.setattr(agents.authz, "team", lambda t: t.key)
    monkeypatch.setattr(agents.events, "commit", commit)
    monkeypatch.setattr(agents.clients, "oce", Client)
    return w


def body(**kw):
    return agents.AgentIn(**({"key": "rev", "name": "Reviewer", "description": "reviews code"} | kw))


def put(w, b, user=None):
    return asyncio.run(agents.save_agent(b, P, Db(w.log, user)))


def refused(w, b, user=None) -> HTTPException:
    with pytest.raises(HTTPException) as e:
        put(w, b, user)
    return e.value


def upsert(w) -> dict:
    return next(params for method, params in w.calls if method == "agents.upsert")


# ---------- the order of a save ----------
def test_oce_svc_is_called_last_after_every_flush(world):
    out = put(world, body(team_ids=[ENG.id]))
    assert world.log == ["add User", "flush", "add WorkspaceMember", "add TeamMember", "flush", "agents.upsert",
                         "commit"]  # fmt: skip
    sent = upsert(world)
    assert sent["workspace_id"] == str(WS) and sent["created_by"] == str(ME)
    assert sent["new"] is True, "the users row was made in this request: oce-svc keeps nothing of an old row"
    assert sent["agent"] == {"key": "rev", "name": "Reviewer", "description": "reviews code", "instructions": "",
                             "profile": None, "harness_key": "chat-safe", "skills": []}  # fmt: skip
    assert out.oce.model_dump() == {"state": "stopped", "synced": True, "reason": None}, "what oce-svc said"


def test_only_a_key_with_no_agent_user_is_sent_as_new(world):
    """GHOST-REGISTRY-ROW: `new` tells oce-svc that a registry row it still has for the key is a leftover."""
    for active in (True, False):  # an edit, and a disabled agent that an admin enables again
        world.calls.clear()
        user = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=active, name="Old")
        put(world, body(), user)
        assert "new" not in upsert(world), "its users row and history exist: the registry row is its own"


def test_the_users_row_is_complete_before_oce_svc_is_asked(world, monkeypatch):
    seen = {}

    class Client:
        async def call(self, method, params):
            seen["user"] = next(r for r in db.added if isinstance(r, User))
            seen["state"] = (seen["user"].name, seen["user"].is_active, seen["user"].id is not None)
            seen["rows"] = [type(r) for r in db.added]
            return OCE_OK

    monkeypatch.setattr(agents.clients, "oce", Client)
    db = Db(world.log)
    asyncio.run(agents._save(db, P, body(team_ids=[ENG.id])))
    assert seen["state"] == ("Reviewer", True, True) and seen["user"].created_by == ME
    assert seen["rows"] == [User, WorkspaceMember, TeamMember]
    assert world.log[-1] == "flush" and "commit" not in world.log, "_save flushes, the route commits"


def test_an_edit_of_an_active_agent_reports_oce_not_synced(world):
    world.upsert = {
        "key": "rev",
        "oce": {"state": "absent", "synced": False, "reason": "OCE is not reachable"},
    }
    user = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=True, name="Old")
    out = put(world, body(name="New"), user)
    assert user.name == "New" and world.log[-2:] == ["agents.upsert", "commit"], "the edit stays"
    assert out.oce.synced is False and out.oce.reason == "OCE is not reachable"
    world.upsert = {"key": "rev"}  # an oce-svc that says nothing about OCE: the save still answers
    assert put(world, body(), user).oce is None
    world.upsert = {"oce": {"state": None, "synced": None, "reason": 7}}  # odd values never break a done save
    assert put(world, body(), user).oce.model_dump() == {"state": "absent", "synced": False, "reason": "7"}


# ---------- all three places or none ----------
def test_oce_not_reachable_is_503_and_nothing_is_saved(world):
    why = "OpenClaw Enterprise is still working on this workspace: the agent was not created"
    world.fail["agents.upsert"] = RpcError(-32013, why)
    e = refused(world, body())
    assert (e.status_code, e.detail) == (503, why), "oce-svc's own sentence, not 'not reachable'"
    assert "commit" not in world.log and world.log[-1] == "agents.upsert", "the request rolls back"
    assert [m for m, _ in world.calls] == ["agents.upsert"], "oce-svc put its own registry back: no disable"
    for why in ("OpenClaw Enterprise answered 401: run make oce-key: the agent was not created",
                "could not read this workspace's OpenAI settings"):  # fmt: skip
        world.fail["agents.upsert"] = RpcError(-32013, why)
        off = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=False, name="Old")
        assert refused(world, body()).detail == why and refused(world, body(), off).detail == why
    world.fail["agents.upsert"] = RpcError(-32013, "")  # no sentence: the fixed text
    assert refused(world, body()).detail == "OpenClaw Enterprise is not reachable: the agent was not created"
    # an edit of an active agent that oce-svc refused (settings unreadable): its own reason, not "not created"
    user = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=True, name="Old")
    world.fail["agents.upsert"] = RpcError(-32013, "could not read this workspace's OpenAI settings")
    e = refused(world, body(model="gpt-b"), user)
    assert (e.status_code, e.detail) == (503, "oce-svc: could not read this workspace's OpenAI settings")


def test_openai_not_set_up_is_400_with_the_text_of_oce_svc(world):
    world.fail["agents.upsert"] = RpcError(-32012, "set up OpenAI first (Organization settings → Agents)")
    e = refused(world, body())
    assert (
        e.status_code == 400 and e.detail == "oce-svc: set up OpenAI first (Organization settings → Agents)"
    )
    assert "commit" not in world.log
    world.fail["agents.upsert"] = RpcError(-32009, "the key 'rev' belongs to another workspace")
    assert refused(world, body()).status_code == 409
    world.fail["agents.upsert"] = RpcError(-32602, "model 'x' is not enabled")
    assert refused(world, body(model="x")).status_code == 400


def test_a_failed_commit_takes_a_new_agent_out_of_oce_again(world):
    world.commit_fails = True
    with pytest.raises(RuntimeError, match="the database went away"):  # the first error goes on
        put(world, body())
    assert world.calls[-1] == ("agents.disable", {"key": "rev", "workspace_id": str(WS)})
    assert world.log[-2:] == ["agents.upsert", "agents.disable"]


def test_a_failed_commit_of_a_re_enabled_agent_disables_it_again(world):
    world.commit_fails = True
    off = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=False, name="Reviewer")
    with pytest.raises(RuntimeError):
        put(world, body(), off)
    assert world.calls[-1][0] == "agents.disable", "it was not active before this save"


def test_a_failed_commit_of_an_edit_disables_nothing(world):
    world.commit_fails = True
    on = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=True, name="Reviewer")
    with pytest.raises(RuntimeError):
        put(world, body(), on)
    assert [m for m, _ in world.calls] == ["agents.upsert"], "the agent was active before: it stays in OCE"


def test_a_failed_disable_does_not_hide_the_first_error(world):
    world.commit_fails = True
    world.fail["agents.disable"] = RpcError(-32013, "OCE is down")
    with pytest.raises(RuntimeError, match="the database went away"):
        put(world, body())
    assert world.calls[-1][0] == "agents.disable", "tried once; oce-svc's reconcile repairs the rest"


# ---------- create is not edit ----------
def test_create_never_overwrites_an_agent_that_has_the_key(world):
    """CREATE-OVERWRITES-EXISTING-KEY: "+ New agent" with a key another admin just took, or a disabled one's."""
    for active in (True, False):
        user = NS(id=uuid.uuid4(), agent_key="rev", kind=agents.UserKind.agent, is_active=active, name="Old")
        e = refused(world, body(name="Mine", create=True), user)
        assert (e.status_code, e.detail) == (409, "'rev' is taken: pick another key")
        assert (user.name, user.is_active) == ("Old", active) and world.log == [] and world.calls == []
        for create in (None, False):  # the edit form: as before
            put(world, body(name="Edited", create=create), user)
            assert user.name == "Edited" and user.is_active
            user.name, user.is_active = "Old", active
        world.log.clear()
        world.calls.clear()
    put(world, body(create=True))  # a free key
    assert world.log[-2:] == ["agents.upsert", "commit"] and "create" not in upsert(world)["agent"]
    assert agents.AgentIn(key="rev", name="R").create is None, "not sent: the route works as before"


# ---------- model, effort and the flag ----------
def test_model_and_effort_are_sent_only_when_the_caller_sent_them(world):
    put(world, body(model="openai/gpt-6-luna", effort="low"))
    assert (upsert(world)["agent"]["model"], upsert(world)["agent"]["effort"]) == ("openai/gpt-6-luna", "low")
    world.calls.clear()
    put(world, body(model=None, effort=""))  # null and "" both mean the workspace default
    assert upsert(world)["agent"]["model"] is None and upsert(world)["agent"]["effort"] is None
    world.calls.clear()
    put(world, body())  # not sent: oce-svc keeps what it has
    assert not {"model", "effort", "can_propose_agents"} & set(upsert(world)["agent"])


def test_only_an_admin_sets_may_design_new_agents(world):
    put(world, body(can_propose_agents=True))
    assert upsert(world)["agent"]["can_propose_agents"] is True
    world.calls.clear()
    put(world, body(can_propose_agents=False))
    assert upsert(world)["agent"]["can_propose_agents"] is False
    world.calls.clear()
    world.log.clear()
    world.admin = False  # a team owner
    e = refused(world, body(can_propose_agents=True))
    assert e.status_code == 403 and "only workspace admins" in e.detail
    assert refused(world, body(can_propose_agents=False)).status_code == 403, "any value, not only true"
    assert world.log == [] and world.calls == [], "refused before anything is written"
    put(
        world, body(team_ids=[ENG.id])
    )  # the owner's own edit: the flag is not sent, so the stored value stays
    assert "can_propose_agents" not in upsert(world)["agent"]


def test_get_agent_shows_model_effort_and_the_flag(world, monkeypatch):
    async def find(*_):
        return NS(agent_key="rev")

    async def out(*_, **__):
        return NS(model_dump=lambda: {"user": USER, "role": "member", "team_ids": []})

    USER = {"id": uuid.uuid4(), "email": "rev@agents.doublea.local", "name": "Reviewer", "is_platform_admin": False,
            "is_active": True, "kind": "agent", "agent_key": "rev"}  # fmt: skip
    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agents, "_out", out)
    world.upsert = None

    class Client:
        async def call(self, method, params):
            assert (method, params) == ("agents.get", {"key": "rev"})
            return {"key": "rev", "model": "openai/gpt-6-luna", "effort": None, "can_propose_agents": True}

    monkeypatch.setattr(agents.clients, "oce", Client)
    d = asyncio.run(agents.get_agent("rev", P, None))
    assert (d.model, d.effort, d.can_propose_agents) == ("openai/gpt-6-luna", None, True)


# ---------- disable ----------
def test_disable_marks_the_user_first_and_names_the_workspace(world, monkeypatch):
    user = NS(id=uuid.uuid4(), agent_key="rev", is_active=True)

    async def find(*_):
        return user

    async def ok(*_):
        return None

    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agents, "may_create", ok)
    asyncio.run(agents.delete_agent("rev", P, Db(world.log)))
    assert user.is_active is False and world.log == ["flush", "agents.disable", "commit"]
    assert world.calls == [("agents.disable", {"key": "rev", "workspace_id": str(WS)})]


def test_disable_does_not_need_oce_svc(world, monkeypatch):
    """DISABLE-NEEDS-OCE-SVC: oce-svc down, or its registry has no row: the disable holds here and oce-svc's
    reconcile does its part. A real refusal (-32009, -32013) still stops it."""
    user = NS(id=uuid.uuid4(), agent_key="rev", is_active=True)

    async def find(*_):
        return user

    async def ok(*_):
        return None

    monkeypatch.setattr(agents, "find", find)
    monkeypatch.setattr(agents, "may_create", ok)
    for err in (httpx.ConnectError("All connection attempts failed"), httpx.ReadTimeout("slow"),
                RpcError(-32004, "agent 'rev' not found")):  # fmt: skip
        world.fail["agents.disable"], user.is_active = err, True
        world.log.clear()
        asyncio.run(agents.delete_agent("rev", P, Db(world.log)))
        assert user.is_active is False and world.log == ["flush", "agents.disable", "commit"], err
    for err, status in ((RpcError(-32009, "agent 'rev' belongs to another workspace"), 409),
                        (RpcError(-32013, "could not read the registry"), 503)):  # fmt: skip
        world.fail["agents.disable"] = err
        world.log.clear()
        with pytest.raises(HTTPException) as e:
            asyncio.run(agents.delete_agent("rev", P, Db(world.log)))
        assert e.value.status_code == status and "commit" not in world.log, "the request rolls back"


# ---------- proposals ----------
def test_accept_runs_the_normal_create_with_the_workspace_and_no_flag(world, monkeypatch):
    prop = {"key": "rev", "name": "Reviewer", "description": "reviews", "status": "pending"}

    async def proposal(*_, **__):
        return WS, prop, [ENG]

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    pid = uuid.uuid4()
    out = asyncio.run(agent_proposals.accept_proposal(pid, P, Db(world.log)))
    sent = upsert(world)
    assert sent["workspace_id"] == str(WS) and sent["created_by"] == str(ME)
    assert sent["agent"]["key"] == "rev" and sent["agent"]["can_propose_agents"] is False, "never by itself"
    assert [m for m, _ in world.calls] == ["agents.upsert", "agent_proposals.decide"]
    assert (
        world.log[-3:] == ["agents.upsert", "agent_proposals.decide", "commit"] and out.oce.state == "stopped"
    )
    assert sent["new"] is True
    world.admin, world.calls[:] = False, []  # a team owner accepts: the same, and no 403 for the flag
    asyncio.run(agent_proposals.accept_proposal(pid, P, Db(world.log)))
    assert upsert(world)["agent"]["can_propose_agents"] is False


def test_accept_is_a_create_never_an_edit(world, monkeypatch):
    """CREATE-OVERWRITES-EXISTING-KEY: accept sends `create`, so the save itself refuses a key that is taken."""
    bodies = []

    async def proposal(*_, **__):
        return WS, {"key": "rev", "name": "Reviewer", "status": "pending"}, []

    async def save(_db, _p, b, **_):
        bodies.append(b)
        return agents.Saved(WS, NS(id=uuid.uuid4(), agent_key="rev"), None, fresh=True)

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    monkeypatch.setattr(agents, "_save", save)
    asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(world.log)))
    assert bodies[0].create is True


def test_accept_with_oce_down_creates_nothing_and_keeps_the_proposal(world, monkeypatch):
    async def proposal(*_, **__):
        return WS, {"key": "rev", "name": "Reviewer", "status": "pending"}, []

    monkeypatch.setattr(agent_proposals, "_proposal", proposal)
    why = "OpenClaw Enterprise is not connected: the agent was not created"
    world.fail["agents.upsert"] = RpcError(-32013, why)
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_proposals.accept_proposal(uuid.uuid4(), P, Db(world.log)))
    assert (e.value.status_code, e.value.detail) == (503, why), "oce-svc's reason, as for + New agent"
    assert [m for m, _ in world.calls] == ["agents.upsert"] and "commit" not in world.log


# ---------- the RPC agents.home ----------
@pytest.fixture
def home_rows(monkeypatch):
    """`rows` in the order the query asks for: by key, then each agent's memberships, oldest first."""
    state = NS(rows=[], queries=[])

    class Session:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return False

        async def execute(self, q):
            state.queries.append(q.compile(compile_kwargs={"literal_binds": True}).string)
            return NS(all=lambda: state.rows)

    monkeypatch.setattr(agent_rpc, "SessionLocal", Session)
    return state


def test_agents_home_lists_every_agent_with_its_first_workspace(home_rows):
    other, a, b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    home_rows.rows = [("plan", WS, a, True), ("plan", other, a, True), ("rev", other, b, False)]
    got = asyncio.run(agent_rpc.agents_home())
    assert got == [
        {
            "key": "plan",
            "workspace_id": str(WS),
            "user_id": str(a),
            "is_active": True,
        },  # the invite is not home
        {"key": "rev", "workspace_id": str(other), "user_id": str(b), "is_active": False},
    ]
    assert asyncio.run(agent_rpc.agents_home(str(WS))) == got[:1]
    assert asyncio.run(agent_rpc.agents_home(str(other))) == got[1:], "plan is a guest there, not at home"
    q = home_rows.queries[0]
    assert "kind = 'agent'" in q and "agent_key IS NOT NULL" in q and "agent_key != 'orchestrator'" in q
    order = q.split("ORDER BY")[1]
    assert order.index("agent_key") < order.index("workspace_members.created_at") < order.index("members.id")


def test_agents_home_refuses_a_bad_workspace_id(home_rows):
    with pytest.raises(RpcError) as e:
        asyncio.run(agent_rpc.agents_home("env"))
    assert e.value.code == -32602 and home_rows.queries == []


def test_agents_home_is_off_when_non_agentic(home_rows, monkeypatch):
    monkeypatch.setattr(agent_rpc, "settings", lambda: NS(non_agentic=True))
    with pytest.raises(RpcError) as e:
        asyncio.run(agent_rpc.agents_home())
    assert e.value.code == -32003 and home_rows.queries == [], "no agent data leaves work-svc"


def test_agents_home_is_on_the_rpc_door():
    assert rpc.rpc.methods["agents.home"] is agent_rpc.agents_home


# ---------- SEC-1: a conversation label from the public run route ----------
def test_a_conversation_sent_to_the_run_route_gets_the_callers_prefix(monkeypatch):
    got = []

    async def start_run(_db, _p, b):
        got.append(b.conversation)
        return {"run_id": "r1"}

    monkeypatch.setattr(agent_runs, "start_run", start_run)
    victim = f"{uuid.uuid4()}:chat:{uuid.uuid4()}"  # another person's chat, as chat_turn.py builds it
    for sent in (victim, f"{ME}:chat:{uuid.uuid4()}", "notes"):
        asyncio.run(agent_runs.create_run(agent_runs.RunIn(agent_key="rev", conversation=sent), P, None))
        assert got[-1] == f"{ME}:api:{sent}" and got[-1] != sent
    asyncio.run(agent_runs.create_run(agent_runs.RunIn(agent_key="rev"), P, None))
    assert got[-1] is None, "no conversation stays none"
