"""Neo4j (async driver): one pool, read / write helpers, JSON-safe values."""

import logging
from functools import lru_cache
from typing import Any

lazy import neo4j
lazy from neo4j import AsyncGraphDatabase, RoutingControl

from ..config import section

logging.getLogger("neo4j.notifications").setLevel(logging.ERROR)  # unknown-type warnings on empty graphs


@lru_cache
def driver():
    n = section("neo4j")
    return AsyncGraphDatabase.driver(
        n["uri"], auth=(n.get("user") or "neo4j", n.get("password") or ""), max_connection_pool_size=50
    )


def database() -> str:
    return section("neo4j").get("database") or "neo4j"


async def read(query: str, **params) -> list[dict[str, Any]]:
    records, _, _ = await driver().execute_query(
        query, parameters_=params, database_=database(), routing_=RoutingControl.READ
    )
    return [plain(r.data()) for r in records]


async def write(query: str, **params) -> dict[str, int]:
    _, summary, _ = await driver().execute_query(query, parameters_=params, database_=database())
    return {k: v for k, v in vars(summary.counters).items() if isinstance(v, int) and v}


async def write_many(statements: list[tuple[str, dict]]) -> dict[str, int]:
    """Run statements in one transaction, in order. Returns summed counters."""
    totals: dict[str, int] = {}

    async def work(tx):
        for q, p in statements:
            res = await tx.run(q, p)
            c = (await res.consume()).counters
            for k, v in vars(c).items():
                if isinstance(v, int) and v:
                    totals[k] = totals.get(k, 0) + v

    async with driver().session(database=database()) as s:
        await s.execute_write(work)
    return totals


async def close() -> None:
    if driver.cache_info().currsize:
        await driver().close()
        driver.cache_clear()


def plain(v: Any) -> Any:
    """Neo4j values → JSON-safe Python (temporal → ISO text, nodes → dict with labels)."""
    if isinstance(v, dict):
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list | tuple):
        return [plain(x) for x in v]
    if isinstance(v, neo4j.graph.Node):
        return {**plain(dict(v)), "_labels": sorted(v.labels)}
    if isinstance(v, neo4j.graph.Relationship):
        return {**plain(dict(v)), "_type": v.type}
    if hasattr(v, "iso_format"):
        return v.iso_format()
    return v
