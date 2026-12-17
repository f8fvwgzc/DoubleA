"""R90: agents reach RAG (`context.search`) and the knowledge graph (`context.neighbors`) through the same guard as
`context.issue` (NON_AGENTIC, Cedar `tool.context_read` on the workspace), clamped, and never outside the workspace.
Unit tests use fakes; the last test runs against Neo4j (skipped when it is not reachable)."""

import asyncio
import time
import uuid

import pytest
from app.features import agent, search
from app.graph import db, ingest
from app.utils import work
from doublea_common.jsonrpc import FORBIDDEN, INVALID_PARAMS, RpcError

WS, AG = "ws-a", "agent-1"


@pytest.fixture
def cedar(monkeypatch):
    """Agents on, Cedar allows; records every decision asked for."""
    seen = {"asked": [], "allow": True}

    async def allowed(agent_id, action, rtype, rid):
        seen["asked"].append((agent_id, action, rtype, rid))
        return seen["allow"]

    monkeypatch.setattr(agent, "non_agentic", lambda: False)
    monkeypatch.setattr(work, "allowed", allowed)
    return seen


@pytest.fixture
def fake_search(monkeypatch):
    """search.query returns hits of two workspaces; Neo4j answers which ids are this workspace's."""
    seen = {"calls": [], "reads": []}
    hits = [
        {"kind": "Issue", "id": "i-mine"},
        {"kind": "Issue", "id": "i-other"},
        {"kind": "File", "id": "f-mine"},
    ]

    async def query(ws, q, kinds, limit):
        seen["calls"].append((ws, q, kinds, limit))
        return {"q": q, "items": [dict(h) for h in hits], "legs": {"work": 2, "code": 1}}

    async def read(cypher, **p):
        seen["reads"].append((cypher, p))
        return [{"id": i} for i in p["ids"] if i.endswith("-mine") and p["ws"] == WS]

    monkeypatch.setattr(search, "query", query)
    monkeypatch.setattr(db, "read", read)
    return seen


def _err(coro) -> int:
    with pytest.raises(RpcError) as e:
        asyncio.run(coro)
    return e.value.code


def test_search_asks_cedar_and_keeps_only_this_workspace(cedar, fake_search):
    out = asyncio.run(agent.context_search(WS, "login bug", agent_id=AG))
    assert cedar["asked"] == [(AG, "tool.context_read", "Workspace", WS)]
    assert [h["id"] for h in out["items"]] == ["i-mine", "f-mine"]  # i-other is another workspace's
    assert out["q"] == "login bug" and out["legs"] == {"work": 2, "code": 1}  # search.query's shape
    assert {c.split(")")[0] for c, _ in fake_search["reads"]} == {"MATCH (n:Issue", "MATCH (n:File"}


def test_search_is_clamped_and_validated(cedar, fake_search):
    asyncio.run(agent.context_search(WS, "x" * 5000, kinds=["Issue"], limit=99, agent_id=AG))
    asyncio.run(agent.context_search(WS, "x", limit=0, agent_id=AG))
    asyncio.run(agent.context_search(WS, "x", agent_id=AG))
    (_, q, kinds, lim), (*_, low), (*_, default) = fake_search["calls"]
    assert len(q) == agent.MAX_Q and kinds == ["Issue"] and (lim, low, default) == (10, 1, 10)
    assert (
        _err(agent.context_search(WS, "x", kinds=["Issue) DETACH DELETE (n"], agent_id=AG)) == INVALID_PARAMS
    )
    assert _err(agent.context_search(WS, "x", limit="lots", agent_id=AG)) == INVALID_PARAMS
    assert _err(agent.context_search(WS, "x", limit=float("inf"), agent_id=AG)) == INVALID_PARAMS
    assert _err(agent.context_search(WS, "x", kinds="Issue", agent_id=AG)) == INVALID_PARAMS


def test_lucene_operator_words_are_plain_words():
    assert search.lucene("why is login NOT") == "why is login (not OR not*)"
    assert search.lucene("AND login") == "and (login OR login*)"
    assert search.lucene("Android") == "(Android OR Android*)"


def test_cedar_deny_and_non_agentic_refuse_before_any_read(cedar, fake_search, monkeypatch):
    cedar["allow"] = False
    assert _err(agent.context_search(WS, "x", agent_id=AG)) == FORBIDDEN
    assert _err(agent.context_neighbors(WS, "Issue", "i-mine", agent_id=AG)) == FORBIDDEN
    cedar["allow"] = True
    monkeypatch.setattr(agent, "non_agentic", lambda: True)
    cedar["asked"].clear()
    assert _err(agent.context_search(WS, "x", agent_id=AG)) == FORBIDDEN
    assert _err(agent.context_neighbors(WS, "Issue", "i-mine", agent_id=AG)) == FORBIDDEN
    assert not cedar["asked"] and not fake_search["calls"] and not fake_search["reads"]


def test_neighbors_checks_the_node_then_clamps(cedar, monkeypatch):
    reads = []

    async def read(cypher, **p):
        reads.append((cypher, p))
        if "LIMIT 1" in cypher:  # the start node, in this workspace?
            return [{"id": p["id"]}] if p["id"] == "i-mine" else []
        if "ORDER BY" in cypher:  # structural edges
            return [
                {"rel": "ASSIGNED_TO", "out": True, "label": "User", "node": {"id": "u-1", "name": "Ada"}}
            ]
        return [{"rel": "ACTIVITY_ON_ISSUE", "out": False, "label": "Activity", "node": {"id": "a-1"}}]

    monkeypatch.setattr(db, "read", read)
    rows = asyncio.run(agent.context_neighbors(WS, "Issue", "i-mine", limit=500, agent_id=AG))
    assert [r["rel"] for r in rows] == [
        "ASSIGNED_TO",
        "ACTIVITY_ON_ISSUE",
    ]  # per-event edges after the others
    (structural, sp), (events, ep) = reads[-2], reads[-1]
    assert (sp["limit"], ep["limit"], sp["ws"]) == (50, 49, WS)
    assert "ACTIVITY_ON_ISSUE" in events and "ACTIVITY_ON_ISSUE" not in structural
    assert "ASSIGNED_TO" in structural and "ORDER BY" not in events  # an event hub is never sorted in full
    reads.clear()
    asyncio.run(agent.context_neighbors(WS, "Issue", "i-mine", limit=-3, agent_id=AG))
    assert reads[-1][1]["limit"] == 1 and len(reads) == 2  # the one row came from structural edges
    assert _err(agent.context_neighbors(WS, "Issue", "i-other", agent_id=AG)) == agent.NOT_FOUND
    n = len(reads)
    assert _err(agent.context_neighbors(WS, "Issue`) DETACH DELETE (x", "i", agent_id=AG)) == INVALID_PARAMS
    assert len(reads) == n  # an unknown label never reaches Cypher


# ── Neo4j: two workspaces, one person in both ─────────────────────────────────────────────────────


def _ids(tag: str) -> dict:
    ws = f"test-{tag}-{uuid.uuid4().hex[:6]}"
    return {"ws": ws, "team": f"{ws}-team", "issue": f"{ws}-i1"}


def _events(x: dict, user: str, word: str) -> list[dict]:
    def ev(entity, id, data):
        return {"sync_id": 0, "ws": x["ws"], "actor": user, "at": "2026-12-17T10:00:00+00:00", "entity": entity,
                "id": id, "action": "upsert", "changes": {}, "data": data}  # fmt: skip

    member = {"user": {"id": user, "name": "Ada", "kind": "human"}, "role": "member"}
    return [
        ev("workspace", x["ws"], {"id": x["ws"], "name": x["ws"], "slug": x["ws"], "owner_id": user}),
        ev("member", user, member),
        ev("team", x["team"], {"id": x["team"], "workspace_id": x["ws"], "name": "T", "key": "TST"}),
        ev("issue", x["issue"], {"id": x["issue"], "team_id": x["team"], "project_id": None, "number": 1,
                                 "identifier": "TST-1", "title": f"{word} handshake fails", "description": "",
                                 "status": "Backlog", "priority": 2, "assignee_id": user, "creator_id": user,
                                 "labels": []}),
    ]  # fmt: skip


def test_two_workspaces_never_mix(monkeypatch):
    a, b, user = _ids("a"), _ids("b"), f"test-user-{uuid.uuid4().hex[:6]}"
    bob = f"{user}-bob"  # only in b
    word = f"zq{uuid.uuid4().hex[:8]}"  # a word only these two issues contain

    async def go():
        try:
            await db.read("RETURN 1 AS ok")
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Neo4j not reachable: {e}")
        try:
            await ingest.apply(_events(a, user, word) + _events(b, user, word))
            # `user` administers b and added bob there: User -> User edges carry no workspace
            await ingest.apply([{**_events(b, bob, word)[1], "actor": user}])
            await db.write("MATCH (u:User {id: $u}), (b:User {id: $b}) "
                           "MERGE (u)-[:CHANGED_MEMBERSHIP {sync_id: -7}]->(b)", u=user, b=bob)  # fmt: skip
            hits = []
            for _ in range(40):  # the full-text index catches up asynchronously
                hits = (await agent.context_search(a["ws"], word, agent_id=AG))["items"]
                if hits:
                    break
                await asyncio.sleep(0.1)
            return {
                "hits": [h["id"] for h in hits],
                "issue": await agent.context_neighbors(a["ws"], "Issue", a["issue"], agent_id=AG),
                "user": await agent.context_neighbors(a["ws"], "User", user, agent_id=AG),
                "foreign": await _code(agent.context_neighbors(a["ws"], "Issue", b["issue"], agent_id=AG)),
                "stranger": await _code(agent.context_neighbors(a["ws"], "User", "nobody", agent_id=AG)),
                "bob": await _code(agent.context_neighbors(a["ws"], "User", bob, agent_id=AG)),
            }
        finally:
            await db.write("MATCH (n) WHERE n.ws IN $ws OR n.id IN $ids DETACH DELETE n",
                           ws=[a["ws"], b["ws"]], ids=[user, bob])  # fmt: skip
            await db.close()

    monkeypatch.setattr(agent, "non_agentic", lambda: False)

    async def allowed(*_):
        return True

    monkeypatch.setattr(work, "allowed", allowed)
    t = time.monotonic()
    r = asyncio.run(go())
    assert r["hits"] == [a["issue"]], f"search after {time.monotonic() - t:.1f}s"  # never b's issue
    assert {(n["rel"], n["node"]["id"]) for n in r["issue"]} >= {("ASSIGNED_TO", user)}  # the User has no ws
    seen = {n["node"]["id"] for n in r["user"]}
    assert a["issue"] in seen and b["issue"] not in seen and b["team"] not in seen and b["ws"] not in seen
    assert bob not in seen  # the user's edge to b's member never reaches a
    assert (
        r["foreign"] == agent.NOT_FOUND and r["stranger"] == agent.NOT_FOUND and r["bob"] == agent.NOT_FOUND
    )


async def _code(coro) -> int | None:
    try:
        await coro
    except RpcError as e:
        return e.code
    return None
