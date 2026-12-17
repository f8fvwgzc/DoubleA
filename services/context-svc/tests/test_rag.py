"""R68/R69: HNSW settings and rebuilds, the Redis embedding cache, the rerank step (no services needed)."""

import asyncio

import pytest
from app.embed import provider, store, worker
from app.features import rerank, search
from app.graph import schema
from app.utils import rcache

P = provider.Provider(base_url="https://api.openai.com/v1", model="text-embedding-3-small", dimensions=4,
                      api_key="sk-test")  # fmt: skip


# --- HNSW ---------------------------------------------------------------------------------------------


def test_vector_indexes_carry_the_hnsw_settings():
    vec = {i.name: i for i in schema.desired() if i.kind == "vector"}
    assert "dx_vec_task" in vec
    c = vec["dx_vec_task"].cypher
    assert "FOR (n:Task) ON (n.embedding) WITH [n.ws]" in c
    assert "`vector.hnsw.m`: 16" in c and "`vector.hnsw.ef_construction`: 100" in c
    assert "`vector.default_search_expansion_factor`: 3.0" in c


def test_a_changed_setting_rebuilds_the_index():
    want = schema.vector_config({"dimensions": 1536, "similarity": "cosine"})
    live = {"vector.dimensions": 1536, "vector.similarity_function": "COSINE", "vector.hnsw.m": 16,
            "vector.hnsw.ef_construction": 100, "vector.default_search_expansion_factor": 3.0,
            "vector.quantization.type": "BINARY"}  # fmt: skip
    assert not schema.drifted(want, live)  # case and undeclared keys do not count
    assert schema.drifted(want, live | {"vector.hnsw.m": 32})
    assert schema.drifted(want, live | {"vector.dimensions": 3072})
    assert schema.drifted(want, {k: v for k, v in live.items() if k != "vector.hnsw.m"})


# --- Redis cache ---------------------------------------------------------------------------------------


@pytest.fixture
def no_redis_state():
    rcache._client, rcache._down_until = None, 0.0
    yield
    rcache._client, rcache._down_until = None, 0.0


def test_vectors_round_trip_as_float32_and_keys_name_the_provider():
    v = [0.25, -1.5, 3.0, 1e-3]
    got = rcache.unpack(rcache.pack(v), 4)
    assert got is not None and all(abs(a - b) < 1e-6 for a, b in zip(got, v, strict=True))
    assert rcache.unpack(rcache.pack(v), 8) is None  # another size: a miss
    k1 = rcache.key("emb", "m@4", "https://api.openai.com/v1", "abc")
    assert k1 == rcache.key("emb", "m@4", "https://api.openai.com/v1/", "abc")
    assert k1 != rcache.key("emb", "m@4", "https://proxy.example/v1", "abc")
    assert k1.startswith("ctx:emb:m@4:") and k1.endswith(":abc")


def test_redis_down_is_a_miss_not_an_error(monkeypatch, no_redis_state):
    monkeypatch.setattr(rcache, "conf", lambda: {"redis": "redis://127.0.0.1:1/0", "retry_after_s": 30})

    async def run():
        first = await rcache.get_vectors(["ctx:emb:x"], 4)
        await rcache.set_vectors({"ctx:emb:x": [1.0, 0, 0, 0]}, 60)
        return first, rcache._redis()

    first, client = asyncio.run(run())
    assert first == {} and client is None  # switched off for `retry_after_s`


class FakeCache:
    def __init__(self, data: dict):
        self.data, self.sets = data, {}

    async def get(self, keys, dims):
        return {k: self.data[k] for k in keys if k in self.data}

    async def put(self, items, ttl):
        self.sets.update(items)


def test_embedder_takes_cached_vectors_and_calls_the_api_for_the_rest(monkeypatch):
    rows = [
        {"id": f"i{n}", "vals": [f"text {n}", None], "h": None, "m": None, "dirty": True} for n in range(3)
    ]
    hashes = [store.digest(store.text_of(r["vals"])) for r in rows]
    cache = FakeCache({rcache.key("emb", P.tag, P.base_url, hashes[1]): [9.0, 9, 9, 9]})
    calls, saved = [], []

    async def fake_rows(label, ws, tag, after, limit, recheck=False):
        return [] if after else rows

    async def fake_save(label, vectors, done, tag):
        saved.extend(vectors)

    async def fake_embed(texts, **kw):
        calls.append(texts)
        return [[float(n), 0, 0, 0] for n in range(len(texts))]

    monkeypatch.setattr(store, "rows", fake_rows)
    monkeypatch.setattr(store, "save", fake_save)
    monkeypatch.setattr(worker.openai_api, "embed", fake_embed)
    monkeypatch.setattr(rcache, "get_vectors", cache.get)
    monkeypatch.setattr(rcache, "set_vectors", cache.put)
    n = asyncio.run(worker._label("Issue", "w1", P, False))
    assert n == {"embedded": 2, "cached": 1, "unchanged": 0, "empty": 0}
    assert calls == [["text 0", "text 2"]]  # one API call, only the misses
    assert {v["id"]: v["v"] for v in saved}["i1"] == [9.0, 9, 9, 9]
    assert set(cache.sets) == {rcache.key("emb", P.tag, P.base_url, h) for h in (hashes[0], hashes[2])}


def test_query_vector_comes_from_redis_before_the_api(monkeypatch):
    search._qvec.clear()
    rkey = rcache.key("qemb", P.tag, P.base_url, store.digest("login bug"))
    cache = FakeCache({rkey: [1.0, 0, 0, 0]})

    async def get(ws):
        return P

    async def no_api(*a, **kw):
        raise AssertionError("the API must not be called on a cache hit")

    monkeypatch.setattr(search.provider, "get", get)
    monkeypatch.setattr(rcache, "get_vectors", cache.get)
    monkeypatch.setattr(search.openai_api, "embed", no_api)
    assert asyncio.run(search._query_vector("w1", "  Login bug ")) == [1.0, 0, 0, 0]
    search._qvec.clear()


# --- rerank -------------------------------------------------------------------------------------------

CONF = {"weights": {"fused": 0.6, "semantic": 0.4}, "closed_penalty": 0.1}


def cand(id, kind="Issue", score=1.0, **kw):
    return {"id": id, "kind": kind, "score": score, **kw}


def test_semantic_similarity_reorders_close_fused_scores():
    cs = [cand("a", score=1.0), cand("b", score=0.9), cand("c", score=0.8)]
    rerank.score(cs, {"a": 0.60, "b": 0.90, "c": 0.75}, CONF)  # scaled: a 0, b 1, c 0.5
    assert {h["id"]: round(h["score"], 2) for h in cs} == {"a": 0.6, "b": 0.94, "c": 0.68}
    assert [h["id"] for h in rerank.mmr(cs, 1.0, 3)] == ["b", "c", "a"]


def test_items_without_a_vector_get_the_mean_and_closed_work_sinks():
    cs = [cand("a", score=1.0, status="Done"), cand("f", kind="Function", score=1.0), cand("b", score=1.0)]
    rerank.score(cs, {"a": 0.9, "b": 0.5}, CONF)
    by = {h["id"]: round(h["score"], 3) for h in cs}
    assert by["f"] == round((0.6 + 0.4 * 0.5) / 1.0, 3)  # mean of scaled (1.0, 0.0)
    assert by["a"] == round(1.0 - 0.1, 3) and by["b"] == round(0.6, 3)


def test_no_query_vector_keeps_fused_order_except_closed_work():
    cs = [cand("a", score=1.0, status="Canceled"), cand("b", score=0.95), cand("t", kind="Task", score=0.5)]
    rerank.score(cs, None, CONF)
    assert [h["id"] for h in rerank.mmr(cs, 1.0, 3)] == ["b", "a", "t"]


def test_mmr_spreads_hits_over_files():
    cs = [cand("f1", kind="Function", score=1.0, file_id="F"), cand("f2", kind="Function", score=0.95, file_id="F"),
          cand("F", kind="File", score=0.9), cand("i", score=0.85)]  # fmt: skip
    assert [h["id"] for h in rerank.mmr(cs, 0.75, 4)] == ["f1", "i", "f2", "F"]
    assert [h["id"] for h in rerank.mmr(cs, 1.0, 2)] == ["f1", "f2"]  # λ = 1: relevance only


def test_a_full_text_index_with_new_labels_is_rebuilt():
    ft = {i.name: i for i in schema.desired() if i.kind == "fulltext"}["dx_ft_work_text"]
    labels = dict(ft.config)["labels"]
    assert "Document" in labels  # uploads are found by their names (R77)
    live = {"labels": tuple(x for x in labels if x != "Document"), "props": dict(ft.config)["props"],
            "fulltext.analyzer": "standard-no-stop-words"}  # fmt: skip
    assert schema.drifted(ft.config, live)
    assert not schema.drifted(ft.config, live | {"labels": labels})
