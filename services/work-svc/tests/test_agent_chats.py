"""R82 agent chat page: private chats, model / skill / scope checks, approval mode inside Cedar, voice, NON_AGENTIC.

The db, Cedar and oce-svc are faked; the routes' live behaviour is checked with curl (aidlc plan u5-oce-svc.md).
"""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import (
    agent_chats,
    agent_models,
    agent_skills,
    agents,
    chat_turn,
    voice,
)
from app.models import AgentChat, Issue, Iteration, Project, Task, Team
from app.schemas import AgentChatPatch, ChatIn, ChatScope, RealtimeIn
from fastapi import HTTPException

WS, OTHER_WS, ME, YOU = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
P = NS(user_id=ME, workspace_id=WS)
CONF = {"api_key": "sk-test-0123456789abcdef", "base_url": "https://api.openai.com/v1", "source": "workspace",
        "models": [{"id": "gpt-a", "efforts": ["low", "high"], "default_effort": "low"},
                   {"id": "gpt-b", "efforts": [], "default_effort": None}], "default_model": "gpt-a"}  # fmt: skip


class Db:
    """db.get by (model, id); everything else is recorded."""

    def __init__(self, rows: dict | None = None) -> None:
        self.rows, self.added, self.commits = rows or {}, [], 0

    async def get(self, model, id, **_kw):
        return self.rows.get((model, id))

    def add(self, row) -> None:
        self.added.append(row)

    async def flush(self) -> None: ...

    async def commit(self) -> None:
        self.commits += 1


@pytest.fixture
def ws(monkeypatch):
    async def in_ws(_db, _p, _action):
        return WS

    monkeypatch.setattr(agents, "in_workspace", in_ws)


@pytest.fixture
def cedar(monkeypatch):
    """Cedar faked: the caller may read the entities in `readable` (entities are the rows themselves)."""
    state = {"readable": set()}

    async def allowed(_db, _p, _action, entity):
        return entity.id in state["readable"]

    monkeypatch.setattr(chat_turn.authz, "allowed", allowed)
    for name in ("team", "issue", "project"):
        monkeypatch.setattr(chat_turn.authz, name, lambda first, *_: first)
    return state


def chat(user=ME, workspace=WS, **kw) -> NS:
    return NS(**{"id": uuid.uuid4(), "workspace_id": workspace, "user_id": user, "number": 1, "title": "t",
                 "agent_key": "assistant", "model": None, "effort": None, "skills": [], "approval": "ask", "scope": {},
                 "issue_id": None, "task_id": None, **kw})  # fmt: skip


# ---------- privacy ----------
def test_someone_elses_chat_is_404_never_403(ws):
    mine, theirs, elsewhere = chat(), chat(user=YOU), chat(workspace=OTHER_WS)
    db = Db({(AgentChat, c.id): c for c in (mine, theirs, elsewhere)})
    assert asyncio.run(agent_chats.owned(db, P, mine.id)) is mine
    for c in (theirs, elsewhere):
        with pytest.raises(HTTPException) as e:
            asyncio.run(agent_chats.owned(db, P, c.id))
        assert e.value.status_code == 404
    with pytest.raises(HTTPException) as e:
        asyncio.run(agent_chats.owned(db, P, uuid.uuid4()))
    assert e.value.status_code == 404


def test_voice_session_for_someone_elses_chat_is_404(ws, monkeypatch):
    async def find(*_):
        return NS(name="Assistant", description="")

    monkeypatch.setattr(agents, "find", find)
    theirs = chat(user=YOU)
    db = Db({(AgentChat, theirs.id): theirs})
    with pytest.raises(HTTPException) as e:
        asyncio.run(voice.create_voice_session(RealtimeIn(agent_key="assistant", chat_id=theirs.id), NS(headers={}),
                                               P, db))  # fmt: skip
    assert e.value.status_code == 404


def test_title_is_the_first_message_cut_near_60():
    assert agent_chats.title_from("  Fix the   login\nbug ") == "Fix the login bug"
    long = "Please look at every open issue in the payments project and tell me which ones block the release"
    t = agent_chats.title_from(long)
    assert len(t) <= 61 and t.endswith("…") and long.startswith(t[:-1]) and not t[:-1].endswith(" ")
    assert agent_chats.title_from("x" * 200) == "x" * 60 + "…"


# ---------- model and effort (R59) ----------
@pytest.mark.parametrize(("model", "effort", "ok"), [
    (None, None, True), ("gpt-a", "high", True), ("gpt-b", None, True), (None, "low", True),
    ("gpt-x", None, False), ("gpt-a", "xhigh", False), ("gpt-b", "low", False), (None, "medium", False),
])  # fmt: skip
def test_models_must_be_enabled(model, effort, ok):
    if ok:
        agent_models.check_model(CONF, model, effort)
    else:
        with pytest.raises(HTTPException) as e:
            agent_models.check_model(CONF, model, effort)
        assert e.value.status_code == 422


def test_nothing_enabled_refuses_a_choice_but_not_the_default():
    agent_models.check_model({"models": []}, None, None)
    with pytest.raises(HTTPException):
        agent_models.check_model({"models": []}, "gpt-a", None)


def test_switching_model_drops_an_effort_it_does_not_offer(monkeypatch):
    async def conf(*_):
        return CONF

    monkeypatch.setattr(agent_models, "openai_conf", conf)
    c = chat(model="gpt-a", effort="high")
    asyncio.run(chat_turn.apply_settings(None, P, c, AgentChatPatch(model="gpt-b"), {"model"}))
    assert (c.model, c.effort) == ("gpt-b", None)


def test_models_route_lists_only_the_enabled_choice(ws, monkeypatch):
    async def conf(*_):
        return {**CONF, "catalog": [{"id": "secret-model"}]}

    monkeypatch.setattr(agent_models, "openai_conf", conf)
    out = asyncio.run(agent_models.list_chat_models(P, None)).model_dump()
    assert [m["id"] for m in out["models"]] == ["gpt-a", "gpt-b"] and out["default_model"] == "gpt-a"
    assert "sk-" not in json.dumps(out) and "catalog" not in out


def test_env_fallback_reads_openai_models(monkeypatch):
    s = agent_models.settings()
    monkeypatch.setattr(s, "openai_models", "gpt-z:low|high, gpt-y")
    conf = agent_models.env_conf()
    assert conf["models"][0] == {"id": "gpt-z", "efforts": ["low", "high"], "default_effort": None}
    assert conf["default_model"] == "gpt-z" and conf["source"] == "env"


# ---------- skills ----------
def test_skills_must_be_in_the_registry(monkeypatch):
    async def oce(method, _params):
        assert method == "skills.list"
        return [{"key": "sql"}, {"key": "release-notes"}]

    monkeypatch.setattr(agents, "oce", oce)
    assert asyncio.run(chat_turn.check_skills(["sql", " sql", "release-notes"])) == ["sql", "release-notes"]
    with pytest.raises(HTTPException) as e:
        asyncio.run(chat_turn.check_skills(["sql", "made-up"]))
    assert e.value.status_code == 422 and "made-up" in e.value.detail


def test_editing_skills_needs_agent_manage(monkeypatch):
    asked = []

    async def in_ws(_db, _p, action):
        asked.append(action)
        if action == "agent.manage":
            raise HTTPException(403, "Cedar denied 'agent.manage'")
        return WS

    async def oce(method, _params):
        return [{"key": "sql", "name": "SQL", "description": "", "body": "x", "version": 2}]

    monkeypatch.setattr(agents, "in_workspace", in_ws)
    monkeypatch.setattr(agents, "oce", oce)
    assert asyncio.run(agent_skills.list_skills(P, None))[0].version == 2
    for call in (lambda: agent_skills.save_skill(agent_skills.SkillIn(key="sql", name="SQL"), P, None),
                 lambda: agent_skills.delete_skill("sql", P, None)):  # fmt: skip
        with pytest.raises(HTTPException) as e:
            asyncio.run(call())
        assert e.value.status_code == 403
    assert asked == ["agent.use", "agent.manage", "agent.manage"]


# ---------- scope and work item visibility ----------
def _world():
    eng, ops = (NS(id=uuid.uuid4(), workspace_id=WS, key=k, name=k) for k in ("ENG", "OPS"))
    far = NS(id=uuid.uuid4(), workspace_id=OTHER_WS, key="FAR", name="FAR")
    pr = NS(id=uuid.uuid4(), team_id=eng.id, name="Payments")
    pr_far = NS(id=uuid.uuid4(), team_id=far.id, name="Far")
    it = NS(id=uuid.uuid4(), team_id=eng.id, number=3, name=None)
    it_ops = NS(id=uuid.uuid4(), team_id=ops.id, number=1, name=None)
    rows = {(Team, x.id): x for x in (eng, ops, far)} | {(Project, x.id): x for x in (pr, pr_far)}
    rows |= {(Iteration, x.id): x for x in (it, it_ops)}
    return Db(rows), eng, ops, pr, pr_far, it, it_ops


def scope(db, **kw):
    return asyncio.run(chat_turn.check_scope(db, P, WS, ChatScope(**kw)))


def test_scope_parts_must_be_visible_else_404(cedar):
    db, eng, ops, pr, pr_far, it, it_ops = _world()
    cedar["readable"] = {eng.id, pr.id, it.id}
    assert scope(db, project_id=pr.id, iteration_id=it.id) == {
        "project_id": str(pr.id),
        "iteration_id": str(it.id),
        "team_id": str(eng.id),
    }  # the team comes along
    for kw in ({"team_id": ops.id}, {"project_id": pr_far.id}, {"iteration_id": it_ops.id},
               {"team_id": uuid.uuid4()}):  # fmt: skip
        with pytest.raises(HTTPException) as e:
            scope(db, **kw)
        assert e.value.status_code == 404, kw
    cedar["readable"] |= {pr_far.id, ops.id, it_ops.id}
    with pytest.raises(HTTPException) as e:  # readable, but another workspace's project: still 404
        scope(db, project_id=pr_far.id)
    assert e.value.status_code == 404


def test_scope_parts_must_fit_together(cedar):
    db, eng, ops, pr, _, it, it_ops = _world()
    cedar["readable"] = {eng.id, ops.id, pr.id, it.id, it_ops.id}
    for kw in ({"team_id": ops.id, "project_id": pr.id}, {"project_id": pr.id, "iteration_id": it_ops.id}):
        with pytest.raises(HTTPException) as e:
            scope(db, **kw)
        assert e.value.status_code == 422
    assert scope(db) == {} and asyncio.run(chat_turn.check_scope(db, P, WS, None)) == {}


def test_issue_and_task_must_be_readable(cedar):
    t = NS(id=uuid.uuid4(), workspace_id=WS)
    i, j = NS(id=uuid.uuid4(), team_id=t.id), NS(id=uuid.uuid4(), team_id=t.id)
    task = NS(id=uuid.uuid4(), issue_id=i.id)
    db = Db({(Team, t.id): t, (Issue, i.id): i, (Issue, j.id): j, (Task, task.id): task})
    c = chat()

    def run(**kw):
        asyncio.run(chat_turn.work_item(db, P, c, ChatIn(message="m", **kw), set(kw)))

    with pytest.raises(HTTPException) as e:
        run(issue_id=i.id)
    assert e.value.status_code == 404
    cedar["readable"] = {i.id}
    run(task_id=task.id)  # the issue comes from the task
    assert (c.issue_id, c.task_id) == (i.id, task.id)
    with pytest.raises(HTTPException) as e:
        run(issue_id=j.id, task_id=task.id)
    assert e.value.status_code == 422


def test_attachments_must_be_mine_and_unsent():
    c = chat()

    def mk():
        return NS(id=uuid.uuid4(), workspace_id=WS, user_id=ME, chat_id=None, message_id=None)

    mine, theirs, sent = mk(), mk(), mk()
    theirs.user_id, sent.message_id = YOU, uuid.uuid4()

    class AttDb(Db):
        async def execute(self, _q):
            return NS(scalars=lambda: [mine, theirs, sent])

    db = AttDb()
    assert asyncio.run(chat_turn.attachments(db, P, c, [mine.id, mine.id])) == [mine]
    for a, code in ((theirs, 404), (sent, 409)):
        with pytest.raises(HTTPException) as e:
            asyncio.run(chat_turn.attachments(db, P, c, [a.id]))
        assert e.value.status_code == code
