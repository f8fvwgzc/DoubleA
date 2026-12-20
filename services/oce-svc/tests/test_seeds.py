"""Startup seeds (R89): harness profiles and skills only, written when missing; no agent is ever created."""

import asyncio

from app import seeds
from app.features import registry
from app.models import Agent, HarnessProfile, Skill


class FakeDb:
    """The session calls `seed` uses, over a dict of rows by (model, key). No Postgres."""

    def __init__(self, rows: dict):
        self.rows, self.added, self.commits = rows, [], 0

    async def get(self, model, key):
        return self.rows.get((model, key))

    def add(self, row) -> None:
        self.added.append(row)
        self.rows[(type(row), row.key)] = row

    async def commit(self) -> None:
        self.commits += 1


def run_seed(monkeypatch, rows: dict | None = None) -> FakeDb:
    db = FakeDb({} if rows is None else rows)

    class Session:
        async def __aenter__(self):
            return db

        async def __aexit__(self, *_):
            return None

    async def no_save(*_a, **_kw):
        raise AssertionError("seed must not create an agent (R89)")

    monkeypatch.setattr(seeds, "Session", Session)
    monkeypatch.setattr(registry, "save", no_save)
    asyncio.run(seeds.seed())
    return db


def test_seed_adds_the_harness_profiles_and_skills_when_missing(monkeypatch):
    db = run_seed(monkeypatch)
    harness = {r.key: r for r in db.added if isinstance(r, HarnessProfile)}
    skills = {r.key: r for r in db.added if isinstance(r, Skill)}
    assert set(harness) == {"chat-safe", "plan-safe", "code-sandboxed", "ask-default", "code-auto"}
    assert set(skills) == {"task-breakdown", "estimation", "code-review", "agent-design"}
    assert len(db.added) == 9 and db.commits == 1
    assert (harness["code-sandboxed"].runner, harness["plan-safe"].output) == ("codex", "json")
    assert all(s.version == 1 and s.body for s in skills.values())


def test_seed_adds_nothing_when_they_are_present(monkeypatch):
    rows = run_seed(monkeypatch).rows
    rows[(HarnessProfile, "chat-safe")].timeout_s = 42  # an admin's change
    again = run_seed(monkeypatch, rows)
    assert again.added == [], "present rows are never written again"
    assert rows[(HarnessProfile, "chat-safe")].timeout_s == 42, "and never overwritten"


def test_seed_adds_only_what_is_missing(monkeypatch):
    rows = run_seed(monkeypatch).rows
    del rows[(Skill, "estimation")]
    assert [(type(r), r.key) for r in run_seed(monkeypatch, rows).added] == [(Skill, "estimation")]


def test_no_agent_is_built_in(monkeypatch):
    """R89: a workspace starts with no agents; people create each one with "+ New agent"."""
    assert not hasattr(seeds, "AGENTS")
    db = run_seed(monkeypatch)  # registry.save raises if seed calls it
    assert not [r for r in db.added if isinstance(r, Agent)]
    assert not [k for k in db.rows if k[0] is Agent]
