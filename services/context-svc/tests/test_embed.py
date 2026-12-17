"""R30 vector leg: embedded text + hash, targets, vector indexes, provider on/off, the embeddings API client."""

import asyncio
import json

import httpx
import pytest
from app.config import ontology
from app.embed import provider, store
from app.graph import schema
from app.graph.writer import Node
from app.utils import openai_api


def test_targets_implement_embedded_with_the_configured_size():
    assert store.targets() == {
        "Issue": ("title", "description"),
        "Task": ("title", "description"),
        "Comment": ("body",),
        "Chunk": ("path", "text"),
    }
    for label in store.targets():
        emb = ontology().node(label).props["embedding"]
        assert emb.type.base == "Vector" and emb.type.dims == provider.dimensions() == 1536


def test_text_and_hash():
    assert store.text_of(["Fix login", None, "  ", "see ENG-2 "]) == "Fix login\nsee ENG-2"
    assert store.digest("a") == store.digest("a") != store.digest("b")
    assert len(store.text_of(["x" * 20000])) == 8000  # embeddings.max_chars


def test_vector_indexes_filter_by_workspace_inside_the_index():
    vec = {i.name: i.cypher for i in schema.desired() if i.kind == "vector"}
    assert set(vec) == {"dx_vec_issue", "dx_vec_task", "dx_vec_comment", "dx_vec_chunk"}
    assert "FOR (n:Issue) ON (n.embedding) WITH [n.ws]" in vec["dx_vec_issue"]
    assert schema.vector_index("Chunk") == "dx_vec_chunk" and schema.vector_index("Team") is None


def test_ingest_marks_only_embedded_labels_dirty():
    ops = [Node("Issue", "i-2", {}), Node("Issue", "i-1", {}), Node("Team", "t-1", {})]
    assert store.dirty_statements(ops) == [
        ("UNWIND $ids AS id MATCH (n:Issue {id: id}) SET n.emb_dirty = true", {"ids": ["i-1", "i-2"]})
    ]


@pytest.fixture
def fresh_cache():
    provider._cache.clear()
    yield
    provider._cache.clear()


def test_provider_follows_the_workspace_key_and_non_agentic(monkeypatch, fresh_cache):
    answer = {"api_key": None, "base_url": "https://api.openai.com/v1"}

    async def call(method, params):
        assert method == "secrets.openai_key" and params == {"workspace_id": "w1"}
        return answer

    monkeypatch.setattr(provider.work, "call", call)
    monkeypatch.setattr(provider, "non_agentic", lambda: False)
    assert asyncio.run(provider.get("w1")) is None and provider.reason("w1").startswith("no OpenAI key")

    provider._cache.clear()
    answer["api_key"] = "sk-test-123456789"
    p = asyncio.run(provider.get("w1"))
    assert p.tag == "text-embedding-3-small@1536" and "sk-test" not in repr(p)

    provider._cache.clear()
    monkeypatch.setattr(provider, "non_agentic", lambda: True)
    assert asyncio.run(provider.get("w1")) is None and provider.reason("w1") == "NON_AGENTIC is on"


def _mock(monkeypatch, handler):
    real = httpx.AsyncClient
    monkeypatch.setattr(
        openai_api.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw)
    )

    async def no_sleep(_):
        return None

    monkeypatch.setattr(openai_api.asyncio, "sleep", no_sleep)


def _call(texts):
    return asyncio.run(openai_api.embed(texts, api_key="sk-secret-abcdef123", base_url="https://x.test/v1/",
                                        model="text-embedding-3-small", dimensions=3))  # fmt: skip


def test_embeddings_api_retries_rate_limits_and_keeps_order(monkeypatch):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if len(seen) == 1:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": {"message": "slow down"}})
        body = json.loads(req.content)
        data = [{"index": i, "embedding": [float(i), 0.0, 1.0]} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": list(reversed(data))})

    _mock(monkeypatch, handler)
    assert _call(["a", "b"]) == [[0.0, 0.0, 1.0], [1.0, 0.0, 1.0]]
    req = seen[-1]
    assert str(req.url) == "https://x.test/v1/embeddings"
    assert req.headers["authorization"] == "Bearer sk-secret-abcdef123"
    assert json.loads(req.content)["dimensions"] == 3 and len(seen) == 2


def test_embeddings_api_refusal_is_not_retried_and_hides_the_key(monkeypatch):
    seen = []

    def handler(req):
        seen.append(req)
        return httpx.Response(
            401, json={"error": {"message": "Incorrect API key provided: sk-secret-abcdef123"}}
        )

    _mock(monkeypatch, handler)
    with pytest.raises(openai_api.EmbeddingError) as e:
        _call(["a"])
    assert e.value.status == 401 and len(seen) == 1 and "abcdef" not in str(e.value)


def test_embeddings_api_checks_the_vector_size(monkeypatch):
    _mock(monkeypatch, lambda req: httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0]}]}))
    with pytest.raises(openai_api.EmbeddingError, match="expected 1×3"):
        _call(["a"])
