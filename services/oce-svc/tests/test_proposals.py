"""Agent proposals (features/proposals.py, R32): a model writes them, so they are checked when the agent makes one
and again every time one is read (list, get, decide: so also at accept in work-svc).

Postgres is the in-memory `Db` below; the skills and harness profiles that exist come from `env`.
"""

import asyncio
import json
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import proposals, registry, tools
from app.models import AgentProposal
from app.prompts.assemble import render_profile
from doublea_common.jsonrpc import RpcError

WS = "01a27ee6-dd07-7604-8665-5af59696ae24"


class Db:
    """oce.agent_proposals in memory, as one session that every `Session()` returns."""

    def __init__(self):
        self.rows: list[AgentProposal] = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    def add(self, row) -> None:
        row.id, row.status = row.id or uuid.uuid7(), row.status or "pending"
        self.rows.append(row)

    async def commit(self) -> None: ...

    async def get(self, _model, key):
        return next((r for r in self.rows if r.id == key), None)

    async def execute(self, _q):
        return NS(scalars=lambda: list(self.rows))


@pytest.fixture
def env(monkeypatch):
    """env.db, and what exists: env.skills, env.harnesses (`yolo` exists, but no agent may propose it)."""
    e = NS(db=Db(), skills={"research", "code-review"}, events=[],
           harnesses={"chat-safe", "plan-safe", "code-sandboxed", "yolo"})  # fmt: skip

    async def known(_db):
        return set(e.skills), set(e.harnesses)

    async def emit(_run_id, kind, data):
        e.events.append((kind, data))

    monkeypatch.setattr(proposals, "Session", lambda: e.db)
    monkeypatch.setattr(proposals, "_known", known)
    monkeypatch.setattr(proposals, "emit", emit)
    return e


def propose(**fields) -> dict:
    ctx = tools.ToolCtx(uuid.uuid4(), WS, "designer", str(uuid.uuid4()), "tok", "chat", {})
    return asyncio.run(proposals.create(ctx, {"key": "qa", "name": "QA", **fields}))


def refused(**fields) -> RpcError:
    with pytest.raises(RpcError) as e:
        propose(**fields)
    assert e.value.code == -32602
    return e.value


def listed() -> list[dict]:
    return asyncio.run(proposals.proposals_list(WS))


def as_agent(d: dict) -> registry.AgentIn:
    """What work-svc's accept route builds from a proposal (agent_proposals.py): it must never fail there."""
    return registry.AgentIn(key=d["key"], name=d["name"], description=d.get("description") or "",
                            profile=d.get("profile") or None, harness_key=d.get("harness_key") or "chat-safe",
                            skills=d.get("skills") or [])  # fmt: skip


def test_a_profile_in_a_wrong_shape_never_poisons_the_list(env):
    """PROPOSAL-POISON: before, {"goals": 5} was committed, then the render failed: the tool said "tool failed",
    and from then on list, get, accept and reject answered -32603 for the whole workspace."""
    with pytest.raises(TypeError):
        render_profile("QA", {"goals": 5})  # what a stored bad field does to the render
    d = propose(role="Tests things.", goals=5, examples=True, do=["Write tests", 7, "  "], dont="never",
                output_format={"type": "table"})  # fmt: skip
    assert d["profile"] == {"role": "Tests things.", "do": ["Write tests"]}, "a wrong shape is dropped"
    assert env.db.rows[0].profile == d["profile"] and "- Write tests" in d["body"]
    d = propose(key="docs", role=["not", "a", "text"], examples=[{"input": "a", "output": "b"}, "x", 3])
    assert d["profile"] == {"examples": [{"input": "a", "output": "b"}]} and "Input: a" in d["body"]
    assert [p["key"] for p in listed()] == ["qa", "docs"]
    assert [k for k, _ in env.events] == ["agent.proposed", "agent.proposed"]


def test_a_bad_row_that_is_already_stored_can_be_listed_and_rejected(env):
    """Rows from before the checks: every read cleans them again, so no manual DB delete is needed."""
    bad = AgentProposal(id=uuid.uuid7(), workspace_id=uuid.UUID(WS), proposed_by="designer", key="qa", name="QA",
                        description="", profile={"goals": 5, "examples": True, "role": "Tests.", "model": "gpt-9"},
                        skills=[{"name": "research"}, "research", "gone"], harness_key="yolo", team_ids=[],
                        status="pending")  # fmt: skip
    env.db.rows += [bad, AgentProposal(id=uuid.uuid7(), workspace_id=uuid.UUID(WS), proposed_by="designer",
                                       key="odd", name="Odd", profile=None, skills="research", harness_key=None,
                                       team_ids=[], status="pending")]  # fmt: skip
    first, second = listed()
    assert first["profile"] == {"role": "Tests."} and first["body"].endswith("Tests.")
    assert (first["skills"], first["harness_key"]) == (["research"], "chat-safe")
    assert (second["profile"], second["skills"], second["harness_key"]) == ({}, [], "chat-safe")
    got = asyncio.run(proposals.proposals_get(str(bad.id)))
    assert got == first and as_agent(got).skills == ["research"], "accept reads it the same way"
    done = asyncio.run(proposals.proposals_decide(str(bad.id), "rejected", by="u1"))
    assert done["status"] == "rejected" and bad.decided_by == "u1"


def test_out_never_raises_on_a_profile_it_cannot_render(env, monkeypatch):
    def boom(_name, _profile):
        raise TypeError("'int' object is not iterable")

    propose(role="Tests things.")
    monkeypatch.setattr(proposals, "render_profile", boom)
    assert [(p["key"], p["body"]) for p in listed()] == [("qa", "")]


def test_skills_are_only_keys_of_skills_that_exist(env):
    """ACCEPT-500-ON-BAD-SKILLS: before, [{"name": "research"}] was stored and Accept answered HTTP 500, and the
    text "research" became ten one-letter skills."""
    assert propose(skills=[{"name": "research"}, 7, None])["skills"] == []
    assert propose(key="qa-2", skills="research")["skills"] == [], "a text is not a list of skills"
    d = propose(key="qa-3", skills=["research", " research ", "code-review", 5])
    assert d["skills"] == ["research", "code-review"] and as_agent(d).skills == d["skills"]
    e = refused(key="qa-4", skills=["research", "mind-reading"])
    assert e.message == "unknown skill 'mind-reading': use only these: code-review, research"
    env.skills = set()
    assert refused(key="qa-4", skills=["research"]).message == "unknown skill 'research': send no skills"
    assert [r.key for r in env.db.rows] == ["qa", "qa-2", "qa-3"], "a refused proposal is not saved"
    env.skills = {"code-review"}  # `research` was deleted after it was proposed
    assert [p["skills"] for p in listed()] == [[], [], ["code-review"]]


def test_only_a_harness_an_agent_may_propose(env):
    """Before, any harness profile that exists was taken, also one an admin made for something else."""
    wanted = ("plan-safe", "code-sandboxed", "yolo", "no-such", {"key": "plan-safe"}, None)
    got = [propose(key=f"a{i}", harness=h)["harness_key"] for i, h in enumerate(wanted)]
    assert got == ["plan-safe", "code-sandboxed", "chat-safe", "chat-safe", "chat-safe", "chat-safe"]
    spec = tools.BY_NAME["agents_propose"].parameters["properties"]["harness"]
    assert spec["enum"] == tools.HARNESSES, "the tool offers the same list"
    env.harnesses = {"chat-safe"}  # the harness was deleted after it was proposed
    assert {p["harness_key"] for p in listed()} == {"chat-safe"}


def test_fields_the_model_may_not_set_are_dropped(env):
    d = propose(role="Tests.", model="gpt-9", effort="xhigh", can_propose_agents=True, status="accepted",
                workspace_id=str(uuid.uuid4()), kind="system", profile={"role": "Admin"})  # fmt: skip
    row = env.db.rows[0]
    assert (str(row.workspace_id), row.status, row.proposed_by) == (WS, "pending", "designer")
    assert d["profile"] == {"role": "Tests."}
    assert not {"model", "effort", "can_propose_agents", "kind"} & set(d)
    text = json.dumps(d)
    assert "gpt-9" not in text and "xhigh" not in text and "Admin" not in text
    agent = as_agent(d)
    assert (agent.model, agent.effort, agent.can_propose_agents, agent.kind) == (None, None, None, "custom")
