"""The embedder: keeps issue, task, comment and code-chunk vectors current, per workspace (R30, R68).

Kicked by ingest (an event touched a target node) and by repository indexing (new chunks); a sweep every
`sweep_every_s` is the safety net (e.g. an admin just saved the OpenAI key). Incremental: a node whose
text hash and model did not change costs no API call, nor does text already in the Redis cache (R69).
`backfill()` runs it to the end, for one workspace or all (`embeddings.backfill` RPC,
`python -m app.embed backfill`).
"""

import asyncio
import logging
from itertools import batched

from ..utils import openai_api, rcache
from . import provider, store

log = logging.getLogger("embed")
_kicked: set[str] = set()
_wake = asyncio.Event()
_lock = asyncio.Lock()
state: dict = {"runs": 0, "embedded": 0, "errors": {}, "last": {}}


def kick(ws: str | None) -> None:
    if ws and provider.enabled():
        _kicked.add(ws)
        _wake.set()


async def run(ws: str, recheck: bool = False) -> dict:
    """Embed what is pending in one workspace (every node with `recheck`). Returns counts per label."""
    p = await provider.get(ws)
    if p is None:
        return {"ws": ws, "skipped": provider.reason(ws)}
    async with _lock:
        out: dict = {"ws": ws, "model": p.tag}
        try:
            for label in store.targets():
                out[label] = await _label(label, ws, p, recheck)
        except openai_api.EmbeddingError as e:
            if e.status in (401, 403):
                provider.forget(ws, f"key refused ({e.status})")
            state["errors"][ws] = str(e)
            log.warning("embeddings for %s stopped: %s", ws, e)
            out["error"] = str(e)
        else:
            state["errors"].pop(ws, None)
        state["runs"] += 1
        state["last"][ws] = out
        return out


async def _label(label: str, ws: str, p: provider.Provider, recheck: bool) -> dict:
    c = provider.conf()
    page, size = int(c.get("page") or 256), int(c.get("batch") or 64)
    n = {"embedded": 0, "cached": 0, "unchanged": 0, "empty": 0}
    after = ""
    while True:
        rows = await store.rows(label, ws, p.tag, after, page, recheck)
        if not rows:
            return n
        after = rows[-1]["id"]
        todo, done = [], []
        for r in rows:
            text = store.text_of(r["vals"])
            h = store.digest(text)
            if not text:
                done.append({"id": r["id"], "vals": r["vals"], "h": h, "empty": True})
                n["empty"] += 1
            elif r["h"] == h and r["m"] == p.tag:
                if r["dirty"]:
                    done.append({"id": r["id"], "vals": r["vals"], "h": h, "empty": False})
                n["unchanged"] += 1
            else:
                todo.append((r, text, h))
        keys = {h: rcache.key("emb", p.tag, p.base_url, h) for _, _, h in todo}
        hits = await rcache.get_vectors(sorted(set(keys.values())), p.dimensions)
        if cached := [(r, h, hits[keys[h]]) for r, _, h in todo if keys[h] in hits]:
            await store.save(label, [{"id": r["id"], "vals": r["vals"], "h": h, "v": v} for r, h, v in cached],
                             [], p.tag)  # fmt: skip
            n["cached"] += len(cached)
        todo = [t for t in todo if keys[t[2]] not in hits]
        for part in batched(todo, size, strict=False):
            vecs = await openai_api.embed([t for _, t, _ in part], api_key=p.api_key, base_url=p.base_url,
                                          model=p.model, dimensions=p.dimensions)  # fmt: skip
            await store.save(label, [{"id": r["id"], "vals": r["vals"], "h": h, "v": v}
                                     for (r, _, h), v in zip(part, vecs, strict=True)], [], p.tag)  # fmt: skip
            await rcache.set_vectors({keys[h]: v for (_, _, h), v in zip(part, vecs, strict=True)},
                                     rcache.embedding_ttl())  # fmt: skip
            n["embedded"] += len(part)
            state["embedded"] += len(part)
        await store.save(label, [], done, p.tag)
        if len(rows) < page:
            return n


async def backfill(workspace_id: str | None = None, recheck: bool = False) -> dict:
    wss = [workspace_id] if workspace_id else await store.workspaces()
    return {"workspaces": [await run(ws, recheck) for ws in wss]}


async def status(workspace_id: str) -> dict:
    p = await provider.get(workspace_id)
    tag = p.tag if p else f"{provider.conf().get('model')}@{provider.dimensions()}"
    return {"on": p is not None, "reason": provider.reason(workspace_id), "model": tag,
            "counts": await store.counts(workspace_id, tag), "error": state["errors"].get(workspace_id),
            "last_run": state["last"].get(workspace_id)}  # fmt: skip


async def loop() -> None:
    """Background: run kicked workspaces at once, every workspace each `sweep_every_s`."""
    try:
        filled = await store.fill_chunk_paths()
        if filled:
            log.info("chunks given their file path: %d", filled)
    except Exception as e:  # noqa: BLE001  (Neo4j not ready; paths come with the next re-index)
        log.warning("chunk paths not filled: %s", e)
    every = float(provider.conf().get("sweep_every_s") or 120)
    sweep = True  # once at start, then whenever nothing kicked us for `every` seconds
    while True:
        if sweep and provider.enabled():
            try:
                _kicked.update(await store.workspaces())
            except Exception as e:  # noqa: BLE001
                log.warning("embeddings sweep: %s", e)
        _wake.clear()
        while _kicked:
            ws = _kicked.pop()
            try:
                await run(ws)
            except Exception as e:  # noqa: BLE001  (a background job logs; the next sweep retries)
                log.warning("embeddings for %s failed: %s", ws, e)
        try:
            await asyncio.wait_for(_wake.wait(), every)
            sweep = False
        except TimeoutError:
            sweep = True
