"""Search (R30): Postgres stays canonical; context-svc ranks. Legs fused with Reciprocal Rank Fusion.

Legs: work full-text, code full-text, file chunks (→ their file), knowledge full-text, vector (issues,
comments and chunks nearest to the query embedding; only when the workspace has embeddings on), and a
graph leg that rewards items linked to several hits (an issue whose comments and files all match).
Then a rerank of the top candidates (features/rerank.py: semantic similarity, closed work, diversity).
Results are scoped to one workspace (`ws`). work-svc filters them with Cedar before users see them.
"""

import asyncio
import logging
import re
from collections import OrderedDict

from ..config import ontology, section
from ..embed import provider
from ..embed import store as embed_store
from ..graph import db
from ..graph.schema import vector_index
from ..utils import openai_api, rcache
from . import rerank

log = logging.getLogger("search")
_qvec: OrderedDict[tuple[str, str, str], list[float]] = (
    OrderedDict()
)  # (model, base URL, query) → vector, LRU

_SPECIAL = re.compile(r'([+\-&|!(){}\[\]^"~*?:\\/])')
WORK = {"Issue", "Task", "Comment", "Project", "Milestone", "Label", "View", "Artifact", "Document"}
OF_CHUNK = "CHUNK_OF_FILE|CHUNK_OF_DOCUMENT"  # a chunk hit stands for its code file or its uploaded Document
KNOWLEDGE = {"Decision", "Problem", "Solution", "Learning", "Concept"}
LEGS = {"work": "dx_ft_work_text", "code": "dx_ft_code_text", "chunk": "dx_ft_chunk_text",
        "knowledge": "dx_ft_knowledge_text"}  # fmt: skip
SHAPE = (
    "n {.id, .title, .name, .identifier, .path, .qualified_name, .repo, .file_id, .start_line, .end_line,"
    " .status, .kind, body: left(n.body, 240), description: left(n.description, 240), text: left(n.text, 400)}"
)


_OPS = {"AND", "OR", "NOT"}  # Lucene operators: as words of the text they are lowered, or the query fails


def lucene(q: str) -> str:
    terms = [_SPECIAL.sub(r"\\\1", t.lower() if t in _OPS else t) for t in q.split() if t.strip()]
    if not terms:
        return ""
    last = terms[-1] + ("*" if len(terms[-1]) >= 2 and not terms[-1].endswith("\\") else "")
    return " ".join([*terms[:-1], f"({terms[-1]} OR {last})"])


async def _leg(index: str, q: str, ws: str, k: int) -> list[dict]:
    return await db.read(
        f"CALL db.index.fulltext.queryNodes($index, $q, {{limit: $k}}) YIELD node AS n, score "
        f"WHERE n.ws = $ws RETURN labels(n)[0] AS kind, score, {SHAPE} AS item",
        index=index, q=q, ws=ws, k=k * 3,
    )  # fmt: skip


async def _chunks(q: str, ws: str, k: int) -> list[dict]:
    return await db.read(
        "CALL db.index.fulltext.queryNodes($index, $q, {limit: $k}) YIELD node AS c, score WHERE c.ws = $ws "
        f"MATCH (c)-[:{OF_CHUNK}]->(n) "
        f"RETURN labels(n)[0] AS kind, score, {SHAPE} AS item, c.start_line AS line, left(c.text, 400) AS snippet",
        index=LEGS["chunk"], q=q, ws=ws, k=k * 3,
    )  # fmt: skip


async def _query_vector(ws: str, q: str) -> list[float] | None:
    p = await provider.get(ws)
    if p is None:
        return None
    key = (p.tag, p.base_url, q.strip().lower())
    if key in _qvec:  # this process first, then Redis (shared, R69), then the API
        _qvec.move_to_end(key)
        return _qvec[key]
    rkey = rcache.key("qemb", p.tag, p.base_url, embed_store.digest(key[2]))
    if (vec := (await rcache.get_vectors([rkey], p.dimensions)).get(rkey)) is None:
        try:
            vec = (await openai_api.embed([key[2]], api_key=p.api_key, base_url=p.base_url, model=p.model,
                                          dimensions=p.dimensions, tries=1,
                                          seconds=float(provider.conf().get("query_timeout_s") or 4)))[0]  # fmt: skip
        except openai_api.EmbeddingError as e:
            log.warning("search without vector leg: %s", e)
            return None
        await rcache.set_vectors({rkey: vec}, rcache.query_ttl())
    _qvec[key] = vec
    if len(_qvec) > 512:
        _qvec.popitem(last=False)
    return vec


async def _vector(q: str, ws: str, k: int) -> tuple[list[float] | None, list[dict] | None]:
    """(query vector, nearest issues, tasks, comments and chunks → their file). HNSW kNN per label, `k`·2
    each, filtered by `ws` inside the index; no exact scans."""
    vec = await _query_vector(ws, q)
    if vec is None:
        return None, None
    rows: list[dict] = []
    for label in embed_store.targets():
        index = vector_index(label)
        if not index:
            continue
        var = "c" if label == "Chunk" else "n"
        tail = (
            f"MATCH (c)-[:{OF_CHUNK}]->(n) "
            f"RETURN labels(n)[0] AS kind, score, {SHAPE} AS item, c.start_line AS line, left(c.text, 400) AS snippet"
            if label == "Chunk"
            else f"RETURN labels(n)[0] AS kind, score, {SHAPE} AS item"
        )
        rows += await db.read(
            f"CYPHER 25 MATCH ({var}:{label}) SEARCH {var} IN (VECTOR INDEX {index} FOR $v "
            f"WHERE {var}.ws = $ws LIMIT $k) SCORE AS score {tail}",
            v=vec, ws=ws, k=k * 2,
        )  # fmt: skip
    return vec, sorted(rows, key=lambda r: -r["score"])


async def _graph(seed_ids: list[str], ws: str, k: int) -> list[dict]:
    rels = [ontology().edge(e).rel for e in section("search").get("graph_boost") or []]
    if not seed_ids or not rels:
        return []
    return await db.read(
        "MATCH (h)-[r]-(n) WHERE h.id IN $ids AND type(r) IN $rels AND n.ws = $ws AND NOT n.id IN $ids "
        f"WITH n, count(DISTINCT h) AS hits ORDER BY hits DESC LIMIT $k "
        f"RETURN labels(n)[0] AS kind, toFloat(hits) AS score, {SHAPE} AS item",
        ids=seed_ids, rels=rels, ws=ws, k=k,
    )  # fmt: skip


async def query(workspace_id: str, q: str, kinds: list[str] | None = None, limit: int | None = None) -> dict:
    s = section("search")
    k, rrf = int(limit or s.get("limit") or 20), float(s.get("rrf_k") or 60)
    lq = lucene(q)
    if not lq:
        return {"q": q, "items": [], "legs": {}}
    legs: dict[str, list[dict]] = {}
    vector = asyncio.create_task(_vector(q, workspace_id, k)) if "vector" in (s.get("legs") or []) else None
    for name in ("work", "code", "knowledge"):
        legs[name] = await _leg(LEGS[name], lq, workspace_id, k)
    legs["chunk"] = await _chunks(lq, workspace_id, k)
    vec, rows = await vector if vector else (None, None)
    if rows is not None:
        legs["vector"] = rows
    seeds = [r["item"]["id"] for rows in legs.values() for r in rows[:10]]
    if "graph" in (s.get("legs") or []):
        legs["graph"] = await _graph(seeds, workspace_id, k)

    fused: dict[str, dict] = {}
    for leg, rows in legs.items():
        rank = 0  # among distinct items: several chunks of one file or document count once, at the best
        for r in rows:
            item = {key: v for key, v in r["item"].items() if v is not None}
            if kinds and r["kind"] not in kinds:
                continue
            hit = fused.setdefault(item["id"], {"kind": r["kind"], **item, "score": 0.0, "legs": []})
            if leg in hit["legs"]:
                continue
            hit["score"] += 1.0 / (rrf + rank + 1)
            hit["legs"].append(leg)
            rank += 1
            if r.get("snippet"):
                hit.setdefault("snippet", r["snippet"])
                hit.setdefault("line", r.get("line"))
    # Group-normalised RRF: code hits appear in several legs (code, chunk, graph) and would bury work
    # items; each group's best hit scores 1.0, so issues, code and knowledge interleave fairly.
    top: dict[str, float] = {}
    for h in fused.values():
        top[_group(h["kind"])] = max(top.get(_group(h["kind"]), 0.0), h["score"])
    for h in fused.values():
        h["score"] = h["score"] / top[_group(h["kind"])] if top[_group(h["kind"])] else 0.0
    rr = s.get("rerank") or {}
    cands = sorted(fused.values(), key=lambda h: (-h["score"], h["kind"]))[
        : max(k, int(rr.get("candidates") or 100))
    ]
    sem = None
    if vec is not None:
        known: dict[str, float] = {}
        for r in legs.get("vector") or []:
            known[r["item"]["id"]] = max(known.get(r["item"]["id"], 0.0), float(r["score"]))
        sem = await rerank.semantic(cands, vec, workspace_id, known)
    rerank.score(cands, sem, rr)
    items = rerank.mmr(cands, float(rr.get("mmr_lambda", 0.75)), k)
    await _attachments(items)
    for h in items:
        h["score"] = round(h["score"], 5)
        h["title"] = _title(h)
    return {"q": q, "items": items, "legs": {name: len(rows) for name, rows in legs.items()}}


def _group(kind: str) -> str:
    return "work" if kind in WORK else ("knowledge" if kind in KNOWLEDGE else "code")


async def _attachments(items: list[dict]) -> None:
    """A Document is one content however often it was uploaded (R78): list the uploads it stands for, so the
    caller can show its names and link to them (work-svc keeps only those the user may read)."""
    ids = [h["id"] for h in items if h["kind"] == "Document"]
    if not ids:
        return
    rows = await db.read(
        "MATCH (a:Attachment)-[:HAS_CONTENT]->(d:Document) WHERE d.id IN $ids "
        "OPTIONAL MATCH (a)-[:ATTACHED_TO]->(i:Issue) OPTIONAL MATCH (a)-[:ATTACHED_TO_TASK]->(t:Task) "
        "WITH d, a, i, t ORDER BY a.created_at DESC "
        "RETURN d.id AS id, collect({id: a.id, filename: a.filename, path: a.path, issue_id: i.id, "
        "task_id: t.id}) AS atts",
        ids=ids,
    )  # fmt: skip
    by = {r["id"]: r["atts"] for r in rows}
    for h in items:
        if h["kind"] == "Document":
            h["attachments"] = by.get(h["id"], [])


def _title(h: dict) -> str:
    if h["kind"] == "Document":
        names = [n for n in (h.get("title") or "").split("\n") if n]
        return (names[0] if names else "file") + (
            f" (+{len(names) - 1} more names)" if len(names) > 1 else ""
        )
    if h["kind"] in ("Issue", "Task"):  # public id first (R79): ENG-12 / ENG-12.3
        return f"{h.get('identifier', '')} {h.get('title', '')}".strip()
    if h["kind"] == "Comment":
        return (h.get("body") or "")[:120]
    return (
        h.get("qualified_name") or h.get("title") or h.get("name") or h.get("path") or h["kind"]
    )  # never a raw id
