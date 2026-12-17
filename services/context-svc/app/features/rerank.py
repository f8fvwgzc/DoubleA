"""Rerank after fusion (R68): a second look at the top `search.rerank.candidates` only, so its cost never
grows with the workspace.

Score = weighted mean of `fused` (group-normalised RRF, 0..1) and `semantic` (cosine to the query vector,
computed inside Neo4j from the stored vectors, min-max scaled over the candidates; an item without a vector
gets the candidates' mean, so having no vector is neither a bonus nor a penalty), minus `closed_penalty`
for Done / Canceled issues and tasks. Then MMR orders them: an item from the same file as one already
picked counts as a near-duplicate, so one file does not fill the page.
Without a query vector (embeddings off, NON_AGENTIC) only the penalty and MMR apply.
"""

from ..graph import db
from ..graph.schema import vector_index

CLOSED = {"Done", "Canceled"}


async def semantic(cands: list[dict], vec: list[float], ws: str, known: dict[str, float]) -> dict[str, float]:
    """Cosine (Neo4j's 0..1 scale) to the query for each candidate that has a vector; files and uploaded
    documents by their best chunk.

    `known`: scores the vector leg already returned. At most one query per label, on ≤ candidates ids.
    """
    sem = dict(known)
    want: dict[str, list[str]] = {}
    for h in cands:
        if h["id"] not in sem and (h["kind"] in ("File", "Document") or vector_index(h["kind"])):
            want.setdefault(h["kind"], []).append(h["id"])
    for label, ids in want.items():
        if label in ("File", "Document"):
            cypher = (f"MATCH (f:{label}) WHERE f.id IN $ids AND f.ws = $ws "
                      "MATCH (c:Chunk)-[:CHUNK_OF_FILE|CHUNK_OF_DOCUMENT]->(f) WHERE c.embedding IS NOT NULL "
                      "RETURN f.id AS id, max(vector.similarity.cosine(c.embedding, $v)) AS s")  # fmt: skip
        else:
            cypher = (f"MATCH (n:{label}) WHERE n.id IN $ids AND n.ws = $ws AND n.embedding IS NOT NULL "
                      "RETURN n.id AS id, vector.similarity.cosine(n.embedding, $v) AS s")  # fmt: skip
        for r in await db.read(cypher, ids=ids, ws=ws, v=vec):
            if r["s"] is not None:
                sem[r["id"]] = float(r["s"])
    return sem


def score(cands: list[dict], sem: dict[str, float] | None, conf: dict) -> None:
    """Set `score` on each candidate (in place)."""
    w = conf.get("weights") or {}
    wf, ws_ = float(w.get("fused", 0.6)), float(w.get("semantic", 0.4))
    penalty = float(conf.get("closed_penalty", 0.1))
    scaled: dict[str, float] = {}
    if sem:
        vals = [sem[h["id"]] for h in cands if h["id"] in sem]
        lo, hi = (min(vals), max(vals)) if vals else (0.0, 0.0)
        for h in cands:
            if h["id"] in sem:
                scaled[h["id"]] = (sem[h["id"]] - lo) / (hi - lo) if hi - lo > 1e-9 else 0.5
        mean = sum(scaled.values()) / len(scaled) if scaled else 0.5
    for h in cands:
        s = h["score"]
        if sem:
            s = (wf * s + ws_ * scaled.get(h["id"], mean)) / (wf + ws_)
        if h["kind"] in ("Issue", "Task") and h.get("status") in CLOSED:
            s -= penalty
        h["score"] = s


def _source(h: dict) -> str | None:
    return h["id"] if h["kind"] == "File" else h.get("file_id")


def mmr(cands: list[dict], lam: float, k: int) -> list[dict]:
    """Greedy maximal marginal relevance with same-file similarity (1 or 0). O(k·c), c ≤ candidates."""
    left = sorted(cands, key=lambda h: (-h["score"], h["kind"], h["id"]))
    picked: list[dict] = []
    seen: set[str] = set()
    while left and len(picked) < k:
        best = max(
            range(len(left)), key=lambda i: lam * left[i]["score"] - (1 - lam) * (_source(left[i]) in seen)
        )
        h = left.pop(best)
        picked.append(h)
        if (src := _source(h)) is not None:
            seen.add(src)
    return picked
