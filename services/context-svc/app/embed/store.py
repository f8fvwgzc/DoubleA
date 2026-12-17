"""Embeddings on the graph: which nodes need a vector, guarded writes, chunk carry-over, counts.

The embedded text is a node's target props joined (`embeddings.targets`); its sha256 is `emb_hash`.
A node needs a vector when it has none for this model, or an event marked it `emb_dirty` and the hash
of its text changed. A vector is written only if the node still holds the text it was made from (an
event or a re-index may change it meanwhile): the props are compared in the same statement.
"""

import hashlib
from functools import lru_cache

from ..config import ontology, section
from ..graph import db
from ..graph.writer import Node


@lru_cache
def targets() -> dict[str, tuple[str, ...]]:
    """label → props. Each label must implement `Embedded` with the configured size."""
    dims = int(section("embeddings").get("dimensions") or 1536)
    out = {}
    for label, props in (section("embeddings").get("targets") or {}).items():
        n = ontology().node(label)
        emb = n.props.get("embedding")
        if emb is None or emb.type.base != "Vector" or emb.type.dims != dims:
            raise ValueError(
                f"embeddings target {label} needs `embedding: Vector({dims})` (implements Embedded)"
            )
        missing = [p for p in props if p not in n.props]
        if missing:
            raise ValueError(f"embeddings target {label}: unknown props {missing}")
        out[label] = tuple(props)
    return out


def text_of(vals: list) -> str:
    text = "\n".join(s for s in (str(v).strip() for v in vals if v is not None) if s)
    return text[: int(section("embeddings").get("max_chars") or 8000)]


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _vals(label: str, var: str = "n") -> str:
    """The target props as Cypher strings, in order (compared with what was embedded)."""
    return "[" + ", ".join(f"coalesce(toString({var}.{p}), '')" for p in targets()[label]) + "]"


async def rows(label: str, ws: str, tag: str, after: str, limit: int, recheck: bool = False) -> list[dict]:
    """Next page (by id) of nodes to look at: pending ones, or every node with `recheck`."""
    pending = "" if recheck else " AND (n.emb_dirty OR n.emb_hash IS NULL OR coalesce(n.emb_model, '') <> $m)"
    return await db.read(
        f"MATCH (n:{label}) WHERE n.ws = $ws AND n.stub IS NULL AND n.id > $after{pending} "
        f"RETURN n.id AS id, n.emb_hash AS h, n.emb_model AS m, coalesce(n.emb_dirty, false) AS dirty, "
        f"{_vals(label)} AS vals ORDER BY n.id LIMIT $k",
        ws=ws, after=after, m=tag, k=limit,
    )  # fmt: skip


async def save(label: str, vectors: list[dict], done: list[dict], tag: str) -> None:
    """vectors: {id, vals, h, v}. done: {id, vals, h, empty}: text unchanged (or empty), no vector to write."""
    guard = f"WHERE {_vals(label)} = r.vals"
    stmts = []
    if vectors:
        stmts.append((
            f"UNWIND $rows AS r MATCH (n:{label} {{id: r.id}}) {guard} "
            "CALL db.create.setNodeVectorProperty(n, 'embedding', r.v) "
            "SET n.emb_hash = r.h, n.emb_model = $m REMOVE n.emb_dirty",
            {"rows": vectors, "m": tag},
        ))  # fmt: skip
    if done:
        stmts.append((
            f"UNWIND $rows AS r MATCH (n:{label} {{id: r.id}}) {guard} "
            "SET n.emb_hash = r.h, n.emb_model = $m REMOVE n.emb_dirty "
            "FOREACH (_ IN CASE WHEN r.empty THEN [1] ELSE [] END | REMOVE n.embedding)",
            {"rows": done, "m": tag},
        ))  # fmt: skip
    if stmts:
        await db.write_many(stmts)


async def saved_chunks(file_ids: list[str]) -> dict[str, tuple[str, list[float]]]:
    """Before a changed file's chunks are rewritten: emb_hash → (model, vector) of the old ones."""
    if "Chunk" not in targets():
        return {}
    found = await db.read(
        "MATCH (c:Chunk) WHERE c.file_id IN $ids AND c.embedding IS NOT NULL AND c.emb_hash IS NOT NULL "
        "RETURN c.emb_hash AS h, c.emb_model AS m, c.embedding AS v",
        ids=file_ids,
    )
    return {r["h"]: (r["m"], r["v"]) for r in found}


async def restore_chunks(ops: list, saved: dict[str, tuple[str, list[float]]]) -> int:
    """New chunks with the same text as an old one get its vector back: no API call for unchanged text."""
    if not saved:
        return 0
    props = targets()["Chunk"]
    keep = []
    for op in ops:
        if isinstance(op, Node) and op.label == "Chunk":
            h = digest(text_of([op.props.get(p) for p in props]))
            if h in saved:
                keep.append({"id": op.id, "h": h, "m": saved[h][0], "v": saved[h][1]})
    if keep:
        await db.write(
            "UNWIND $rows AS r MATCH (c:Chunk {id: r.id}) "
            "CALL db.create.setNodeVectorProperty(c, 'embedding', r.v) SET c.emb_hash = r.h, c.emb_model = r.m",
            rows=keep,
        )
    return len(keep)


def dirty_statements(ops: list) -> list[tuple[str, dict]]:
    """Statements for ingest: nodes an event wrote may have new text, so the embedder re-checks them."""
    ids: dict[str, set[str]] = {}
    for op in ops:
        if isinstance(op, Node) and op.label in targets():
            ids.setdefault(op.label, set()).add(op.id)
    return [(f"UNWIND $ids AS id MATCH (n:{label} {{id: id}}) SET n.emb_dirty = true", {"ids": sorted(found)})
            for label, found in sorted(ids.items())]  # fmt: skip


async def workspaces() -> list[str]:
    return [r["id"] for r in await db.read("MATCH (w:Workspace) WHERE w.stub IS NULL RETURN w.id AS id")]


async def counts(ws: str, tag: str) -> dict[str, dict]:
    out = {}
    for label in targets():
        r = await db.read(
            f"MATCH (n:{label}) WHERE n.ws = $ws AND n.stub IS NULL RETURN count(n) AS total, "
            "count(CASE WHEN n.embedding IS NOT NULL AND n.emb_model = $m THEN 1 END) AS embedded, "
            "count(CASE WHEN n.emb_dirty OR n.emb_hash IS NULL OR coalesce(n.emb_model, '') <> $m "
            "THEN 1 END) AS pending",
            ws=ws, m=tag,
        )  # fmt: skip
        out[label] = r[0] if r else {"total": 0, "embedded": 0, "pending": 0}
    return out


async def fill_chunk_paths() -> int:
    """Chunks indexed before they carried `path` get it from their file (once per start)."""
    c = await db.write(
        "MATCH (c:Chunk)-[:CHUNK_OF_FILE]->(f:File) WHERE c.path IS NULL AND f.path IS NOT NULL "
        "SET c.path = f.path"
    )
    return c.get("properties_set", 0)
