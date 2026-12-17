"""Integration (R68/R69): HNSW recall against exact cosine in the real Neo4j, and the real Redis cache.

Skipped when Neo4j / Redis are not reachable. Uses its own label and index (same HNSW settings and
workspace filter as production) and removes both afterwards.
"""

import asyncio
import math
import random
import uuid

import pytest
from app.embed import provider
from app.graph import db, schema
from app.utils import rcache

LABEL, INDEX = "DxRecallProbe", "test_recall_probe"
N, QUERIES, K = 1000, 20, 10


def _data(dims: int) -> tuple[list[list[float]], list[list[float]]]:
    """Clustered points (like real text: topics, not uniform noise) and queries near the clusters."""
    rnd = random.Random(7)
    centers = [[rnd.gauss(0, 1) for _ in range(dims)] for _ in range(40)]

    def near(c: list[float]) -> list[float]:
        return [x + rnd.gauss(0, 0.6) for x in c]

    return [near(rnd.choice(centers)) for _ in range(N)], [near(rnd.choice(centers)) for _ in range(QUERIES)]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True)) / (math.hypot(*a) * math.hypot(*b))


async def _recall(ws: str) -> float:
    dims = provider.dimensions()
    pts, qs = _data(dims)
    for i in range(0, N, 200):
        await db.write(f"UNWIND $rows AS r CREATE (n:{LABEL} {{id: r.id, ws: $ws, embedding: r.v}})",
                       rows=[{"id": f"p{j}", "v": pts[j]} for j in range(i, min(i + 200, N))], ws=ws)  # fmt: skip
    conf = ", ".join(
        f"`{k}`: {v!r}" for k, v in schema.vector_config({"dimensions": dims, "similarity": "cosine"})
    )
    await db.write(f"CREATE VECTOR INDEX {INDEX} IF NOT EXISTS FOR (n:{LABEL}) ON (n.embedding) WITH [n.ws] "
                   f"OPTIONS {{indexConfig: {{{conf}}}}}")  # fmt: skip
    await db.write("CALL db.awaitIndexes(300)")
    hits = 0
    for q in qs:
        exact = sorted(range(N), key=lambda j: -_cos(q, pts[j]))[:K]
        rows = await db.read(f"CYPHER 25 MATCH (n:{LABEL}) SEARCH n IN (VECTOR INDEX {INDEX} FOR $v "
                             f"WHERE n.ws = $ws LIMIT $k) SCORE AS s RETURN n.id AS id", v=q, ws=ws, k=K)  # fmt: skip
        hits += len({f"p{j}" for j in exact} & {r["id"] for r in rows})
    return hits / (QUERIES * K)


def test_hnsw_recall_at_10_against_exact_cosine():
    async def run():
        db.driver.cache_clear()  # a driver from another test's event loop is not reusable here
        try:
            await db.read("RETURN 1 AS ok")
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"Neo4j not reachable: {e}")
        ws = f"test-{uuid.uuid4().hex[:8]}"
        try:
            return await _recall(ws)
        finally:
            await db.write(f"DROP INDEX {INDEX} IF EXISTS")
            await db.write(f"MATCH (n:{LABEL}) DETACH DELETE n")
            await db.close()

    recall = asyncio.run(run())
    print(f"HNSW recall@{K}: {recall:.3f}")
    assert recall >= 0.95


def test_redis_cache_round_trip():
    async def run():
        rcache._client, rcache._down_until = None, 0.0
        key = f"ctx:emb:test@4:x:{uuid.uuid4().hex}"
        try:
            await rcache.set_vectors({key: [0.5, -0.25, 1.0, 2.0]}, 60)
            got = await rcache.get_vectors([key, key + "-missing"], 4)
            r = rcache._redis()
            if r is None:
                pytest.skip("Redis not reachable")
            ttl = await r.ttl(key)
            await r.delete(key)
            return key, got, ttl
        finally:
            if rcache._client is not None:
                await rcache._client.aclose()
            rcache._client = None

    key, got, ttl = asyncio.run(run())
    assert got == {key: [0.5, -0.25, 1.0, 2.0]}  # the missing key is simply absent
    assert 0 < ttl <= 60
