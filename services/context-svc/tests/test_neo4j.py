"""Integration: events → Neo4j through the real writer (skipped when Neo4j is not reachable).

Writes into a throwaway workspace id and deletes it afterwards.
"""

import asyncio
import hashlib
import math
import re
import uuid

import pytest
from app.features import agent
from app.graph import db, ingest
from doublea_common.jsonrpc import RpcError

WS = f"test-{uuid.uuid4().hex[:8]}"
U1, U2, U3, TEAM, ISSUE, ISSUE2 = (f"{WS}-{x}" for x in ("u1", "u2", "u3", "team", "i1", "i2"))
P1, P2, REPO, REPO2 = (f"{WS}-{x}" for x in ("p1", "p2", "repo", "repo2"))


def ev(sync_id, entity, action, id, data=None, changes=None):
    return {"sync_id": sync_id, "ws": WS, "actor": U1, "at": "2026-12-16T10:00:00+00:00", "entity": entity,
            "id": id, "action": action, "changes": changes or {}, "data": data}  # fmt: skip


def issue(**kw):
    base = {"id": ISSUE, "team_id": TEAM, "project_id": None, "milestone_id": None, "iteration_id": None,
            "number": 1, "identifier": "TST-1", "title": "Fix login", "description": "", "status": "Backlog",
            "priority": 2, "estimate": None, "assignee_id": U2, "creator_id": U1, "labels": []}  # fmt: skip
    return {**base, **kw}


async def _scenario():
    member = {"user": {"id": U1, "name": "Ada", "kind": "human"}, "role": "workspace_admin"}
    await ingest.apply([
        ev(0, "workspace", "upsert", WS, {"id": WS, "name": "T", "slug": WS, "owner_id": U1}),
        ev(0, "member", "upsert", U1, member),
        ev(0, "team", "upsert", TEAM, {"id": TEAM, "workspace_id": WS, "name": "Test", "key": "TST"}),
        ev(0, "issue", "upsert", ISSUE2, issue(id=ISSUE2, identifier="TST-2", title="Other", assignee_id=None)),
        ev(0, "team_member", "upsert", TEAM, {"user": {"id": U1, "name": "Ada"}, "role": "owner"}),
        ev(0, "team_member", "upsert", TEAM, {"user": {"id": U3, "name": "Bo"}, "role": "member"}),
    ])  # fmt: skip
    await ingest.apply([ev(10**12, "issue", "created", ISSUE, issue())])
    update = ev(10**12 + 1, "issue", "updated", ISSUE, issue(status="InProgress", assignee_id=U1,
                description="blocked by TST-2"), {"status": "InProgress", "assignee_id": U1})  # fmt: skip
    await ingest.apply([update])
    replay = await ingest.apply([update])  # same event id again (retried push / outbox redelivery)
    await ingest.apply([ev(10**12 + 2, "team_member", "deleted", TEAM, None, {"user_id": U3})])
    repo = {"id": REPO, "workspace_id": WS, "team_id": TEAM, "project_ids": [P1, P2], "provider": "github",
            "full_name": "acme/api", "status": "ready", "created_by": U1}  # fmt: skip
    await ingest.apply([
        *(ev(0, "project", "upsert", p, {"id": p, "team_id": TEAM, "name": p[-2:], "status": "planned"})
          for p in (P1, P2)),
        ev(0, "repository", "upsert", REPO, repo),
        ev(0, "repository", "upsert", REPO2, {**repo, "id": REPO2, "full_name": "acme/web", "project_ids": []}),
    ])  # fmt: skip
    both = await agent._repo(WS, None, P1)
    await ingest.apply(
        [
            ev(
                10**12 + 3,
                "repository",
                "updated",
                REPO,
                {**repo, "project_ids": [P2]},
                {"project_unlinked": P1},
            )
        ]
    )  # fmt: skip (R76: link change only, no indexing)
    q = lambda c, **p: db.read(c, ws=WS, **p)  # noqa: E731
    return {
        "assignee": await q("MATCH (:Issue {id: $i})-[:ASSIGNED_TO]->(u) RETURN collect(u.id) AS x", i=ISSUE),
        "changed": await q("MATCH (:User {id: $u})-[e:CHANGED_STATUS]->(:Issue {id: $i}) "
                           "RETURN e.from AS f, e.to AS t", u=U1, i=ISSUE),  # fmt: skip
        "timeline": await q("MATCH (a:Activity)-[:NEXT_ACTIVITY]->(b:Activity) WHERE a.ws = $ws "
                            "RETURN a.action AS a, b.action AS b"),  # fmt: skip
        "mention": await q(
            "MATCH (:Issue {id: $i})-[:ISSUE_MENTIONS_ISSUE]->(t) RETURN t.identifier AS x", i=ISSUE
        ),
        "admin": await q("MATCH (:User {id: $u})-[:ADMINISTERS_WORKSPACE]->(:Workspace {id: $ws}) "
                         "RETURN count(*) AS n", u=U1),  # fmt: skip
        "stub": await q("MATCH (u:User {id: $u}) RETURN u.stub AS stub", u=U2),
        "team": await q(
            "MATCH (u:User)-[:MEMBER_OF_TEAM]->(:Team {id: $t}) RETURN collect(u.id) AS x", t=TEAM
        ),
        "owner": await q("MATCH (u:User)-[:OWNS_TEAM]->(:Team {id: $t}) RETURN collect(u.id) AS x", t=TEAM),
        "replay": replay,
        "projects": await q("MATCH (:Repository {id: $r})-[:REPOSITORY_OF_PROJECT]->(p) RETURN collect(p.id) AS x",
                            r=REPO),  # fmt: skip
        "scoped": (both, await agent._repo(WS, None, P2), sorted(await agent._repo(WS, None, P1))),
        "foreign": await _rpc_error(agent._repo(WS, None, f"{WS}-not-a-project")),
    }


async def _rpc_error(coro):
    try:
        await coro
    except RpcError as e:
        return e.code
    return None


async def _cleanup():
    await db.write("MATCH (n) WHERE n.ws = $ws OR n.id STARTS WITH $ws DETACH DELETE n", ws=WS)
    await db.write("MATCH (n:Activity) WHERE n.sync_id >= 1000000000000 DETACH DELETE n")
    await db.close()


def test_events_build_the_graph():
    async def run():
        try:
            await db.read("RETURN 1 AS ok")
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Neo4j not reachable: {e}")
        last = await ingest.last_sync_id()
        try:
            return await _scenario()
        finally:
            await db.write("MATCH (s:DxSync {id: 'work-svc'}) SET s.last = $l", l=last)
            await _cleanup()

    r = asyncio.run(run())
    assert r["assignee"] == [{"x": [U1]}]  # replaced, not added
    assert r["changed"] == [{"f": "Backlog", "t": "InProgress"}]
    assert {"a": "created", "b": "updated"} in r["timeline"]
    assert r["mention"] == [{"x": "TST-2"}]
    assert r["admin"] == [{"n": 1}]
    assert r["stub"] == [{"stub": True}]  # U2 never had its own event
    assert r["team"] == [{"x": [U1]}] and r["owner"] == [{"x": [U1]}]  # only U3 left the team
    assert r["replay"]["skipped"] == 1 and r["replay"]["ops"] == 0
    assert r["projects"] == [{"x": [P2]}]  # unlinked from P1, still serves P2
    assert r["scoped"] == ([REPO], [REPO], sorted([REPO, REPO2]))  # P1 has none left → whole workspace
    assert r["foreign"] == agent.NOT_FOUND  # an unknown project is not "the whole workspace"


# ── Embeddings (R30 vector leg) with a deterministic fake provider: no key, no network ──────────

WS2 = f"test-{uuid.uuid4().hex[:8]}"
TEAM2, IA, IB, CM, RID = (f"{WS2}-{x}" for x in ("team", "ia", "ib", "c1", "repo"))


def _fake_vec(text: str) -> list[float]:
    v = [0.0] * 1536
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.sha256(w.encode()).hexdigest(), 16) % 1536] += 1.0
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def _issue2(id, ident, title, desc, status="Backlog"):
    return {"id": id, "team_id": TEAM2, "project_id": None, "milestone_id": None, "iteration_id": None, "number": 1,
            "identifier": ident, "title": title, "description": desc, "status": status, "priority": 1,
            "estimate": None, "assignee_id": None, "creator_id": None, "labels": []}  # fmt: skip


def _up(entity, id, data):
    return {
        "sync_id": 0,
        "ws": WS2,
        "actor": None,
        "entity": entity,
        "id": id,
        "action": "upsert",
        "data": data,
    }


async def _embed_scenario(monkeypatch, root) -> dict:
    from app.code import indexer
    from app.embed import provider, worker
    from app.features import search
    from app.utils import openai_api, rcache

    calls: list[list[str]] = []

    async def fake_embed(texts, **kw):
        calls.append(list(texts))
        return [_fake_vec(t) for t in texts]

    fake = provider.Provider(base_url="http://fake", model="fake-embed", dimensions=1536, api_key="k")

    async def on(ws):
        return fake

    monkeypatch.setattr(openai_api, "embed", fake_embed)
    monkeypatch.setattr(provider, "get", on)
    monkeypatch.setattr(provider, "enabled", lambda: True)
    monkeypatch.setattr(rcache, "conf", lambda: {})  # no Redis: counts here are about the API path
    out: dict = {}
    await ingest.apply([
        _up("workspace", WS2, {"id": WS2, "name": "E", "slug": WS2, "owner_id": None}),
        _up("team", TEAM2, {"id": TEAM2, "workspace_id": WS2, "name": "Emb", "key": "EMB"}),
        _up("issue", IA, _issue2(IA, "EMB-1", "Login page crashes", "OAuth callback throws on expired token")),
        _up("issue", IB, _issue2(IB, "EMB-2", "Dark mode colors", "Palette contrast is too low")),
        _up("comment", CM, {"id": CM, "issue_id": IA, "author_id": None, "body": "Stack trace: token refresh"}),
    ])  # fmt: skip
    out["first"] = await worker.run(WS2)
    out["again"] = await worker.run(WS2)  # nothing changed: no API call
    n = len(calls)
    await ingest.apply([_up("issue", IB, _issue2(IB, "EMB-2", "Dark mode palette", "Palette contrast is too low")),
                        _up("issue", IA, _issue2(IA, "EMB-1", "Login page crashes",
                                                 "OAuth callback throws on expired token", "InProgress"))])  # fmt: skip
    out["edit"] = await worker.run(WS2)  # IB's title changed; IA only changed status
    out["edit_calls"] = calls[n:]
    out["dirty_left"] = await db.read(
        "MATCH (n:Issue) WHERE n.ws = $ws AND n.emb_dirty RETURN count(n) AS n", ws=WS2
    )
    out["search"] = await search.query(WS2, "expired token callback")

    async def off(ws):
        return None

    monkeypatch.setattr(provider, "get", off)
    out["search_off"] = await search.query(WS2, "expired token callback")
    monkeypatch.setattr(provider, "get", on)

    src = root / "a.py"
    src.write_text("\n".join(f"x{i} = {i}" for i in range(120)) + "\n")
    await indexer.index({"id": RID, "ws": WS2}, root, "sha1", blobs=None, analyse=False)
    out["chunks_first"] = (await worker.run(WS2))["Chunk"]
    src.write_text("\n".join(f"x{i} = {i}" for i in range(119)) + "\nx119 = 'changed'\n")
    await indexer.index({"id": RID, "ws": WS2}, root, "sha2", blobs=None, analyse=False)
    out["chunks_edit"] = (await worker.run(WS2))["Chunk"]
    out["status"] = await worker.status(WS2)
    return out


def test_embeddings_incremental_and_vector_leg(monkeypatch, tmp_path):
    async def run():
        try:
            await db.read("RETURN 1 AS ok")
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Neo4j not reachable: {e}")
        try:
            return await _embed_scenario(monkeypatch, tmp_path)
        finally:
            await db.write("MATCH (n) WHERE n.ws = $ws OR n.id STARTS WITH $ws DETACH DELETE n", ws=WS2)
            await db.close()

    r = asyncio.run(run())
    assert r["first"]["Issue"]["embedded"] == 2 and r["first"]["Comment"]["embedded"] == 1
    assert r["again"]["Issue"]["embedded"] == 0 and r["again"]["Comment"]["embedded"] == 0
    assert r["edit"]["Issue"] == {"embedded": 1, "cached": 0, "unchanged": 1, "empty": 0}
    assert r["edit_calls"] == [["Dark mode palette\nPalette contrast is too low"]]
    assert r["dirty_left"] == [{"n": 0}]
    top = r["search"]["items"][0]
    assert r["search"]["legs"]["vector"] > 0 and top["id"] == IA and "vector" in top["legs"]
    assert "vector" not in r["search_off"]["legs"] and r["search_off"]["items"][0]["id"] == IA
    assert r["chunks_first"]["embedded"] == 3  # 120 lines, 60-line chunks overlapping by 10
    assert r["chunks_edit"]["embedded"] == 1  # only the last chunk's text changed; two kept their vectors
    assert all(c["pending"] == 0 for c in r["status"]["counts"].values()) and r["status"]["on"]
