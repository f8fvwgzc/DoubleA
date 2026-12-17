"""Index a repository snapshot into Neo4j, incrementally by file sha256 (R28).

walk → hash → diff with the graph → re-extract changed files → write in batches → links that
need the whole repo (imports, DependsOn) → orphan cleanup → NetworkX analysis (analysis.py).
"""

import asyncio
import fnmatch
import hashlib
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from ..config import ontology, section
from ..embed import store as embed_store
from ..graph import db, writer
from ..graph.writer import Link, Node, Via
from . import build, imports
from .extract import extract
from .languages import language_of
lazy from ..embed import worker as embedder

log = logging.getLogger("indexer")
OWNED = ("Class", "Interface", "Function", "Method", "Variable", "Endpoint", "Config", "Service", "Workflow",
         "Job", "Script", "Chunk")  # fmt: skip
BATCH = 40


def walk(root: Path) -> list[tuple[str, Path, int]]:
    c = section("code")
    ignore_dirs = set(c.get("ignore_dirs") or [])
    ignore_files = c.get("ignore_files") or []
    allow = set(c.get("allow_files") or [])
    max_bytes = int(c.get("max_file_bytes") or 1_000_000)
    out = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        dirnames[:] = sorted(
            d for d in dirnames if d not in ignore_dirs and not d.startswith(".") or d == ".github"
        )
        for name in sorted(filenames):
            full = Path(dirpath) / name
            if full.is_symlink():
                continue
            if name not in allow and any(fnmatch.fnmatch(name, pat) for pat in ignore_files):
                continue
            size = full.stat().st_size
            if size > max_bytes or size == 0:
                continue
            out.append((full.relative_to(root).as_posix(), full, size))
    return out


def _read(full: Path) -> tuple[bytes, str] | None:
    data = full.read_bytes()
    if b"\0" in data[:8192]:
        return None
    return data, data.decode("utf-8", "replace")


async def index(repo: dict, root: Path, sha: str, blobs=None, analyse: bool = True) -> dict:
    """repo: {id, ws}. Returns counts. Safe to re-run: unchanged files are skipped."""
    t0, rid, ws = time.monotonic(), repo["id"], repo["ws"]
    c = section("code")
    chunking = (int(c.get("chunk_lines") or 60), int(c.get("chunk_overlap") or 10))
    listed = await asyncio.to_thread(walk, root)
    texts: dict[str, tuple[Path, int]] = {p: (full, size) for p, full, size in listed}
    known = {r["path"]: r["sha"] for r in await db.read(
        "MATCH (f:File {repo: $repo}) RETURN f.path AS path, f.sha256 AS sha", repo=rid)}  # fmt: skip
    paths = set(texts)
    ix = imports.Index(paths)
    commit = f"{rid}:c:{sha}"
    now = datetime.now(UTC)
    await writer.run([Node("Commit", commit, {"ws": ws, "sha": sha, "repo": rid, "indexed_at": now, "files": len(paths)}),
                      Link("HasCommit", rid, commit), Via("HeadCommit", rid, [commit])])  # fmt: skip

    removed = sorted(set(known) - paths)
    changed, skipped, ops, batch_files = 0, 0, [], []
    for path in sorted(paths):
        full, size = texts[path]
        read = await asyncio.to_thread(_read, full)
        if read is None:
            skipped += 1
            continue
        data, text = read
        digest = hashlib.sha256(data).hexdigest()
        if known.get(path) == digest:
            continue
        changed += 1
        lang = language_of(path)
        facts = await asyncio.to_thread(extract, data, lang) if lang else None
        resolved = []
        for spec, names in facts.imports if facts else []:
            resolved += imports.resolve(lang, path, spec, names, ix)
        blob_key = await blobs.put(digest, data) if blobs else None
        ctx = build.Ctx(ws, rid, commit)
        build.file_ops(ctx, path, text, size, digest, lang, facts, resolved, blob_key, chunking)
        ops += ctx.ops
        batch_files.append(build.file_id(rid, path))
        if len(batch_files) >= BATCH:
            await _flush(batch_files, ops)
            batch_files, ops = [], []
    if batch_files:
        await _flush(batch_files, ops)
    if removed:
        fids = [build.file_id(rid, p) for p in removed]
        await _clear(fids)
        await db.write("MATCH (f:File) WHERE f.id IN $ids DETACH DELETE f", ids=fids)
    await _directories(rid, ws, paths)
    if removed or changed:
        await _repo_links(rid)
    if set(known) != paths and known:
        await _reresolve(rid, ix)
    await _orphans(rid, ws)
    stats = {"files": len(paths), "changed": changed, "removed": len(removed), "binary": skipped,
             "seconds": round(time.monotonic() - t0, 2), "head_sha": sha}  # fmt: skip
    if analyse and (changed or removed):
        from . import analysis

        stats["analysis"] = await analysis.run(rid, ws)
    log.info("indexed %s: %s", rid, stats)
    if changed:
        embedder.kick(ws)  # new chunks need vectors
    return stats


def _file_edge_rels() -> list[str]:
    o = ontology()
    keep = {"FileInRepository"}
    return [e.rel for e in o.edges.values() if e.src == "File" and e.graph == "code" and e.name not in keep]


async def _clear(fids: list[str]) -> None:
    """Remove what a file owns before it is written again."""
    stmts = [(f"MATCH (n:{label}) WHERE n.file_id IN $ids DETACH DELETE n", {"ids": fids}) for label in OWNED]
    stmts.append(("MATCH (f:File)-[r]->() WHERE f.id IN $ids AND type(r) IN $rels DELETE r",
                  {"ids": fids, "rels": _file_edge_rels()}))  # fmt: skip
    await db.write_many(stmts)


async def _flush(fids: list[str], ops: list) -> None:
    saved = await embed_store.saved_chunks(fids)  # unchanged chunk text keeps its vector, no API call
    await _clear(fids)
    await writer.run(ops)
    await embed_store.restore_chunks(ops, saved)


async def _directories(rid: str, ws: str, paths: set[str]) -> None:
    dirs = {""}
    for p in paths:
        parts = p.split("/")[:-1]
        for n in range(1, len(parts) + 1):
            dirs.add("/".join(parts[:n]))
    did = lambda d: f"{rid}:d:/{d}"  # noqa: E731
    ops: list = [Node("Directory", did(d), {"ws": ws, "repo": rid, "path": d or "/", "name": d.rsplit("/", 1)[-1] or "/"})
                 for d in sorted(dirs)]  # fmt: skip
    ops.append(Via("RootDirectory", rid, [did("")]))
    for d in dirs - {""}:
        ops.append(Link("ContainsDirectory", did(d.rsplit("/", 1)[0] if "/" in d else ""), did(d)))
    for p in paths:
        ops.append(Link("ContainsFile", did(p.rsplit("/", 1)[0] if "/" in p else ""), build.file_id(rid, p)))
    await writer.run(ops)
    await db.write("MATCH (d:Directory {repo: $repo}) WHERE NOT d.id IN $keep DETACH DELETE d",
                   repo=rid, keep=[did(d) for d in dirs])  # fmt: skip


async def _repo_links(rid: str) -> None:
    await db.write_many([
        ("MATCH (:Repository {id: $repo})-[d:DEPENDS_ON]->() DELETE d", {"repo": rid}),
        ("MATCH (r:Repository {id: $repo}) MATCH (c:Config {repo: $repo})-[x:DECLARES_DEPENDENCY]->(p:Package) "
         "WITH r, p, collect(x)[0] AS x MERGE (r)-[d:DEPENDS_ON]->(p) SET d.version = x.version, d.scope = x.scope",
         {"repo": rid}),
    ])  # fmt: skip


async def _reresolve(rid: str, ix: imports.Index) -> None:
    """Files were added or removed: imports of unchanged files may now resolve differently."""
    rows = await db.read("MATCH (f:File {repo: $repo}) WHERE f.imports IS NOT NULL "
                         "RETURN f.path AS path, f.language AS lang, f.imports AS specs", repo=rid)  # fmt: skip
    links = []
    for r in rows:
        for spec in r["specs"]:
            for _, conf, target in imports.resolve(r["lang"], r["path"], spec, [], ix):
                if target:
                    links.append(
                        {"s": build.file_id(rid, r["path"]), "t": build.file_id(rid, target), "c": conf}
                    )
    await db.write_many([
        ("MATCH (f:File {repo: $repo})-[r:IMPORTS_FILE]->() DELETE r", {"repo": rid}),
        ("UNWIND $rows AS x MATCH (a:File {id: x.s}), (b:File {id: x.t}) "
         "MERGE (a)-[r:IMPORTS_FILE]->(b) SET r.confidence = x.c", {"rows": links}),
    ])  # fmt: skip


async def _orphans(rid: str, ws: str) -> None:
    await db.write_many([
        ("MATCH (s:Symbol {repo: $repo}) WHERE NOT (s)--() DELETE s", {"repo": rid}),
        ("MATCH (m:Module {repo: $repo}) WHERE NOT (m)--() DELETE m", {"repo": rid}),
        ("MATCH (e:EnvVar {repo: $repo}) WHERE NOT (e)--() DELETE e", {"repo": rid}),
        ("MATCH (p:Package {ws: $ws}) WHERE NOT (p)--() DELETE p", {"ws": ws}),
        ("MATCH (c:Commit {repo: $repo}) WHERE NOT (c)<-[:HEAD_COMMIT]-() AND NOT (c)<-[:INDEXED_AT]-() "
         "DETACH DELETE c", {"repo": rid}),
    ])  # fmt: skip


async def remove(rid: str) -> None:
    """Repository deleted: drop its whole code graph."""
    for label in (
        *OWNED,
        "File",
        "Directory",
        "Symbol",
        "Module",
        "EnvVar",
        "Commit",
        "Community",
        "ImportCycle",
        "Insight",
    ):
        await db.write(f"MATCH (n:{label} {{repo: $repo}}) DETACH DELETE n", repo=rid)
