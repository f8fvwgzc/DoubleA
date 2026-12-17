"""Document worker (R77, R78): attachments → one Document per (workspace, sha256) → chunks.

A Document no attachment points at any more (the last upload was deleted) is removed with its chunks.
An attachment whose content is already a Document is only linked to it (`HAS_CONTENT`) and its name added to
the Document's title: no download, no extraction, no embedding. A new content is fetched through work-svc's
`files.url` (presigned, short-lived), checked against its sha256, extracted, chunked and written in one
transaction; the embedder then picks up the chunks (`Chunk` target). Not AI: runs with NON_AGENTIC too
(only embedding is off then). Kicked by attachment events; a sweep every `sweep_every_s` catches up.
"""

import asyncio
import hashlib
import logging
from datetime import UTC, datetime

lazy import httpx

from ..config import ontology, section
from ..embed import worker as embedder
from ..graph import db, writer
from ..graph.writer import Link, Node
from ..utils import work
from . import extract

log = logging.getLogger("docs")
_kicked: set[str] = set()
_wake = asyncio.Event()
_lock = asyncio.Lock()
state: dict = {"runs": 0, "linked": 0, "extracted": 0, "unsupported": 0, "failed": 0, "errors": {}}


def conf() -> dict:
    return section("documents")


def doc_id(ws: str, sha: str) -> str:
    return f"{ws}:doc:{sha}"


def kick(ws: str | None) -> None:
    if ws:
        _kicked.add(ws)
        _wake.set()


class Transient(Exception):
    """work-svc or MinIO unreachable: leave the attachment pending, the next run retries."""


async def _fetch(ws: str, a: dict) -> bytes:
    try:
        info = await work.call("files.url", {"workspace_id": ws, "attachment_id": a["id"]})
        limit = int(conf().get("max_bytes") or 20 * 2**20)
        async with httpx.AsyncClient(timeout=60) as c, c.stream("GET", info["url"]) as r:
            if r.status_code != 200:
                raise Transient(f"object store answered {r.status_code}")
            data = b""
            async for part in r.aiter_bytes():
                data += part
                if len(data) > limit:
                    raise extract.Unsupported("larger than the upload limit")
    except (httpx.HTTPError, OSError) as e:
        raise Transient(type(e).__name__) from e
    except extract.Unsupported:
        raise
    except Exception as e:  # noqa: BLE001  (RPC error: attachment gone, work-svc down …)
        raise Transient(str(e)[:200]) from e
    return data


def _node(label: str, id: str, props: dict) -> Node:
    """Typed by the ontology (dates, enums); a None clears the property."""
    typed = ontology().coerce_node(label, {k: v for k, v in props.items() if v is not None})
    return Node(label, id, typed | {k: None for k, v in props.items() if v is None})


def _ops(ws: str, a: dict, data: bytes) -> tuple[list, dict]:
    """Graph writes for a new content: Document (+ chunks), and the link from this attachment."""
    did, name = doc_id(ws, a["sha"]), a["path"] or a["filename"]
    c = conf()
    props = {"ws": ws, "sha256": a["sha"], "title": name, "content_type": a.get("ct"), "size": len(data),
             "extracted_at": datetime.now(UTC).isoformat()}  # fmt: skip
    ops: list = []
    if hashlib.sha256(data).hexdigest() != a["sha"]:
        props |= {"status": "failed", "error": "content does not match its sha256", "chunks": 0}
    else:
        try:
            text = extract.extract(data, name, a.get("ct"), c)[: int(c.get("max_chars") or 2_000_000)]
        except extract.Unsupported as e:
            props |= {"status": "unsupported", "error": str(e), "chunks": 0}
        else:
            parts = extract.chunks(text, int(c.get("chunk_lines") or 60), int(c.get("chunk_overlap") or 10))
            props |= {"status": "ready", "error": None, "chars": len(text), "chunks": len(parts)}
            for n, (start, end, body) in enumerate(parts):
                cid = f"{did}#ch{n}"
                ops.append(_node("Chunk", cid, {"ws": ws, "path": name, "kind": "document", "text": body[:8000],
                                                "start_line": start, "end_line": end}))  # fmt: skip
                ops.append(Link("ChunkOfDocument", cid, did))
    ops.insert(0, _node("Document", did, props))
    ops.append(Link("HasContent", a["id"], did))
    return ops, props


async def _link_known(ws: str, a: dict) -> bool:
    """The content is already a Document: link this attachment and add its name. True when linked."""
    name = a["path"] or a["filename"]
    rows = await db.write(
        "MATCH (a:Attachment {id: $aid}), (d:Document {id: $did}) "
        "MERGE (a)-[:HAS_CONTENT]->(d) "
        "SET d.title = CASE WHEN $name IN split(d.title, '\\n') THEN d.title ELSE d.title + '\\n' + $name END",
        aid=a["id"], did=doc_id(ws, a["sha"]), name=name,
    )  # fmt: skip
    return bool(rows.get("relationships_created") or rows.get("properties_set"))


async def _collect(ws: str) -> int:
    """Documents no upload points at any more (the last one was deleted) go, with their chunks."""
    res = await db.write(
        "MATCH (d:Document) WHERE d.ws = $ws AND NOT ()-[:HAS_CONTENT]->(d) "
        "OPTIONAL MATCH (c:Chunk)-[:CHUNK_OF_DOCUMENT]->(d) DETACH DELETE c, d",
        ws=ws,
    )
    return int(res.get("nodes_deleted") or 0)


async def run(ws: str) -> dict:
    """Process the workspace's attachments that have no content yet; drop contents nothing uses."""
    out = {"ws": ws, "linked": 0, "extracted": 0, "unsupported": 0, "failed": 0, "pending": 0}
    async with _lock:
        out["removed"] = await _collect(ws)
        pending = await db.read(
            "MATCH (a:Attachment) WHERE a.ws = $ws AND a.sha256 IS NOT NULL AND NOT (a)-[:HAS_CONTENT]->() "
            "OPTIONAL MATCH (d:Document {id: $ws + ':doc:' + a.sha256}) "
            "RETURN a.id AS id, a.sha256 AS sha, a.filename AS filename, a.path AS path, "
            "a.content_type AS ct, d IS NOT NULL AS known ORDER BY a.id LIMIT 500",
            ws=ws,
        )  # fmt: skip
        done: set[str] = set()  # contents written in this run: a second upload of one is only linked
        for a in pending:
            if (a["known"] or a["sha"] in done) and await _link_known(ws, a):
                out["linked"] += 1
                continue
            try:
                data = await _fetch(ws, a)
            except Transient as e:
                out["pending"] += 1
                state["errors"][ws] = str(e)
                log.warning("attachment %s not fetched yet: %s", a["id"], e)
                continue
            except extract.Unsupported as e:
                data, a = b"", a | {"unsupported": str(e)}
            ops, props = _ops(ws, a, data) if "unsupported" not in a else _unreadable(ws, a)
            await writer.run(ops)
            done.add(a["sha"])
            out[{"ready": "extracted"}.get(props["status"], props["status"])] += 1
        for k in ("linked", "extracted", "unsupported", "failed"):
            state[k] += out[k]
        state["runs"] += 1
    if out["extracted"]:
        embedder.kick(ws)
    return out


def _unreadable(ws: str, a: dict) -> tuple[list, dict]:
    did = doc_id(ws, a["sha"])
    props = {"ws": ws, "sha256": a["sha"], "title": a["path"] or a["filename"], "content_type": a.get("ct"),
             "status": "unsupported", "error": a["unsupported"], "chunks": 0,
             "extracted_at": datetime.now(UTC).isoformat()}  # fmt: skip
    return [_node("Document", did, props), Link("HasContent", a["id"], did)], props


async def loop() -> None:
    """Background: run kicked workspaces at once; every workspace with attachments each `sweep_every_s`."""
    every = float(conf().get("sweep_every_s") or 120)
    sweep = True
    while True:
        if sweep:
            try:
                rows = await db.read("MATCH (a:Attachment) WHERE a.sha256 IS NOT NULL AND NOT (a)-[:HAS_CONTENT]->() "
                                     "RETURN DISTINCT a.ws AS ws UNION MATCH (d:Document) "
                                     "WHERE NOT ()-[:HAS_CONTENT]->(d) RETURN DISTINCT d.ws AS ws")  # fmt: skip
                _kicked.update(r["ws"] for r in rows)
            except Exception as e:  # noqa: BLE001
                log.warning("documents sweep: %s", e)
        _wake.clear()
        while _kicked:
            ws = _kicked.pop()
            try:
                await run(ws)
            except Exception as e:  # noqa: BLE001  (a background job logs; the next sweep retries)
                log.warning("documents for %s failed: %s", ws, e)
        try:
            await asyncio.wait_for(_wake.wait(), every)
            sweep = False
        except TimeoutError:
            sweep = True
