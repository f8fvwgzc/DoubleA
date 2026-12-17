"""Typed batch writer: graph ops → grouped UNWIND Cypher, one transaction per batch.

Ops (made by mapping.py, the code indexer, or agents through graph.write):
    Node(label, id, props)              MERGE by id, SET props, clear `stub`
    Via(edge, src, dsts, reverse)       replace the src's edges of this type (dst's if reverse)
    Link(edge, src, dst, link_id, props)   MERGE one edge, SET props
    Unlink(edge, src, dst) / UnlinkId(edge, link_id)
    Append(edge, src, dst, sync_id, props) MERGE on sync_id: one edge per event, replay-safe
    Next(activity_id, entity_id, sync_id)  NEXT_ACTIVITY from the entity's previous Activity
    Delete(label, id)                   DETACH DELETE
Missing endpoints are created as `stub` nodes and filled when their own event arrives.
Labels and relationship types come from the ontology only, never from callers' strings.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..config import ontology
from . import db


@dataclass
class Node:
    label: str
    id: str
    props: dict[str, Any]


@dataclass
class Via:
    edge: str
    src: str
    dsts: list[str]
    reverse: bool = False


@dataclass
class Link:
    edge: str
    src: str
    dst: str
    link_id: str | None = None
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class Unlink:
    edge: str
    src: str
    dst: str


@dataclass
class UnlinkId:
    edge: str
    link_id: str


@dataclass
class Append:
    edge: str
    src: str
    dst: str
    sync_id: int
    props: dict[str, Any] = field(default_factory=dict)


@dataclass
class Next:
    activity_id: str
    entity_id: str
    sync_id: int


@dataclass
class Delete:
    label: str
    id: str


PHASES = [Node, Via, Unlink, UnlinkId, Link, Append, Next, Delete]


def statements(ops: list) -> list[tuple[str, dict]]:
    """Group ops by (phase, type) into UNWIND statements; later ops of the same key win."""
    o = ontology()
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for op in ops:
        match op:
            case Node():
                o.node(op.label)
                groups[(0, "node", op.label)].append({"id": op.id, "props": op.props})
            case Via():
                groups[(1, "via", op.edge, op.reverse)].append({"k": op.src, "ids": op.dsts})
            case Unlink():
                groups[(2, "unlink", op.edge)].append({"src": op.src, "dst": op.dst})
            case UnlinkId():
                groups[(3, "unlink_id", op.edge)].append({"link_id": op.link_id})
            case Link():
                groups[(4, "link", op.edge)].append(
                    {"src": op.src, "dst": op.dst, "props": {**op.props, "link_id": op.link_id}}
                )
            case Append():
                groups[(5, "append", op.edge)].append(
                    {"src": op.src, "dst": op.dst, "sync_id": op.sync_id, "props": op.props}
                )
            case Next():
                groups[(6, "next")].append(vars(op))
            case Delete():
                groups[(7, "delete", op.label)].append({"id": op.id})
    out = []
    for key in sorted(groups, key=lambda k: (k[0], str(k[1:]))):
        rows = groups[key]
        if key[1] == "via":
            rows = list({r["k"]: r for r in rows}.values())  # last value per source wins
        out.append((_cypher(key), {"rows": rows}))
    return out


def _cypher(key: tuple) -> str:
    kind = key[1]
    if kind == "node":
        return (f"UNWIND $rows AS r MERGE (n:{key[2]} {{id: r.id}}) "
                "SET n += r.props REMOVE n.stub")  # fmt: skip
    if kind == "delete":
        return f"UNWIND $rows AS r MATCH (n:{key[2]} {{id: r.id}}) DETACH DELETE n"
    if kind == "next":
        return ("UNWIND $rows AS r MATCH (a:Activity {id: r.activity_id}) "
                "CALL (a, r) { MATCH (p:Activity {entity_id: r.entity_id}) WHERE p.sync_id < r.sync_id "
                "RETURN p ORDER BY p.sync_id DESC LIMIT 1 } "
                "MERGE (p)-[:NEXT_ACTIVITY]->(a)")  # fmt: skip
    e = ontology().edge(key[2])
    src, dst, rel = e.src, e.dst, e.rel
    if kind == "via":
        reverse = key[3]
        me, other = (dst, src) if reverse else (src, dst)
        old = f"(a)<-[old:{rel}]-(b)" if reverse else f"(a)-[old:{rel}]->(b)"
        new = "(b)-[:{0}]->(a)" if reverse else "(a)-[:{0}]->(b)"
        return (f"UNWIND $rows AS r MERGE (a:{me} {{id: r.k}}) ON CREATE SET a.stub = true "
                f"WITH a, r CALL (a, r) {{ MATCH {old} WHERE NOT b.id IN r.ids DELETE old }} "
                f"WITH a, r UNWIND r.ids AS bid MERGE (b:{other} {{id: bid}}) ON CREATE SET b.stub = true "
                f"MERGE {new.format(rel)}")  # fmt: skip
    if kind == "unlink":
        return f"UNWIND $rows AS r MATCH (:{src} {{id: r.src}})-[e:{rel}]->(:{dst} {{id: r.dst}}) DELETE e"
    if kind == "unlink_id":
        return f"UNWIND $rows AS r MATCH ()-[e:{rel} {{link_id: r.link_id}}]->() DELETE e"
    if kind == "link":
        return (f"UNWIND $rows AS r MERGE (a:{src} {{id: r.src}}) ON CREATE SET a.stub = true "
                f"MERGE (b:{dst} {{id: r.dst}}) ON CREATE SET b.stub = true "
                f"MERGE (a)-[e:{rel}]->(b) SET e += r.props")  # fmt: skip
    if kind == "append":
        return (f"UNWIND $rows AS r MATCH (b:{dst} {{id: r.dst}}) "
                f"MERGE (a:{src} {{id: r.src}}) ON CREATE SET a.stub = true "
                f"MERGE (a)-[e:{rel} {{sync_id: r.sync_id}}]->(b) SET e += r.props")  # fmt: skip
    raise ValueError(kind)


async def run(ops: list, extra: list[tuple[str, dict]] | None = None) -> dict[str, int]:
    stmts = statements(ops) + (extra or [])
    return await db.write_many(stmts) if stmts else {}
