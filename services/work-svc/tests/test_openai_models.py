"""R59: OpenAI connection and model choice (no network)."""

import asyncio
import json

import httpx
import pytest
from app.utils import openai_models as oai

REAL_CLIENT = httpx.AsyncClient
NOW = 1_800_000_000
DAY = 86400
MODELS = [
    {"id": "gpt-new", "created": NOW - 10 * DAY, "owned_by": "openai"},
    {"id": "gpt-mid", "created": NOW - 60 * DAY, "owned_by": "openai"},
    {"id": "gpt-old", "created": NOW - 400 * DAY, "owned_by": "openai"},
    {"id": "text-embedding-3-large", "created": NOW - 5 * DAY, "owned_by": "openai"},
    {"id": "tts-1-hd", "created": NOW - 5 * DAY, "owned_by": "openai"},
]


def test_base_url_rules():
    assert oai.check_base_url("https://api.openai.com/v1/") == "https://api.openai.com/v1"
    assert oai.check_base_url("http://localhost:11434/v1") == "http://localhost:11434/v1"
    assert oai.check_base_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"
    for bad in ("http://example.com/v1", "ftp://x/v1", "https://user:pw@api.openai.com/v1", "not a url",
                "https://api.openai.com/v1?key=1"):  # fmt: skip
        with pytest.raises(oai.OpenAIError):
            oai.check_base_url(bad)


def _mock(monkeypatch, status: int, body: dict | None = None):
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"] = str(req.url), req.headers.get("authorization")
        return httpx.Response(status, json=body or {})

    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: REAL_CLIENT(transport=httpx.MockTransport(handler), **kw)
    )
    return seen


def test_list_models_filters_and_sorts(monkeypatch):
    seen = _mock(monkeypatch, 200, {"data": MODELS})
    out = asyncio.run(oai.list_models("https://api.openai.com/v1", "sk-test-key-123"))
    assert [m["id"] for m in out] == ["gpt-new", "gpt-mid", "gpt-old"]  # no embeddings / tts
    assert seen["url"] == "https://api.openai.com/v1/models" and seen["auth"] == "Bearer sk-test-key-123"
    assert [m["id"] for m in oai.recent(out, now=NOW)] == ["gpt-new", "gpt-mid"]


def test_rejected_key_and_wrong_server(monkeypatch):
    _mock(monkeypatch, 401)
    with pytest.raises(oai.OpenAIError, match="rejected"):
        asyncio.run(oai.list_models("https://api.openai.com/v1", "sk-bad-key-123"))
    _mock(monkeypatch, 200, {"hello": 1})
    with pytest.raises(oai.OpenAIError, match="models API"):
        asyncio.run(oai.list_models("https://api.openai.com/v1", "sk-test-key-123"))


def test_choose_validates_and_keep_valid_drops_gone_models():
    d = oai.normal({"api_key": "k", "catalog": MODELS[:3]})
    c = oai.choose(d, [{"id": "gpt-new", "efforts": ["high", "low", "bogus"], "default_effort": "low"},
                       {"id": "gpt-mid", "efforts": []}], "gpt-new")  # fmt: skip
    assert c["models"][0] == {"id": "gpt-new", "efforts": ["low", "high"], "default_effort": "low"}
    assert c["models"][1]["default_effort"] is None and c["default_model"] == "gpt-new"
    with pytest.raises(oai.OpenAIError, match="not in the model list"):
        oai.choose(d, [{"id": "gpt-unknown", "efforts": []}], "gpt-unknown")
    with pytest.raises(oai.OpenAIError, match="default model"):
        oai.choose(d, [{"id": "gpt-new", "efforts": []}], "gpt-mid")
    with pytest.raises(oai.OpenAIError, match="default effort"):
        oai.choose(d, [{"id": "gpt-new", "efforts": ["low"], "default_effort": "high"}], "gpt-new")
    later = oai.keep_valid({**c, "catalog": MODELS[1:3]})  # gpt-new disappeared
    assert [m["id"] for m in later["models"]] == ["gpt-mid"] and later["default_model"] == "gpt-mid"


def test_load_accepts_old_plain_key_rows():
    assert oai.load("sk-old-plain-key")["base_url"] == oai.DEFAULT_BASE_URL
    assert oai.load(json.dumps({"api_key": "k", "base_url": "http://localhost:1/v1"}))["models"] == []
    assert oai.load(None) == {}


# ---------- efforts a model does not take (gpt-6-luna has no `minimal`) ----------
REFUSED = {"error": {"code": "unsupported_value", "type": "invalid_request_error", "param": "reasoning.effort",
                     "message": "Unsupported value: 'minimal' is not supported with the 'gpt-new' model. "
                                "Supported values are: 'none', 'low', 'medium', 'high', 'xhigh', and 'max'."}}  # fmt: skip


def _provider(answers: dict, seen: list):
    """A fake /responses: `answers` maps an effort to (status, json); other efforts answer 200."""

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((body["model"], body["reasoning"]["effort"], body["max_output_tokens"]))
        assert request.headers["authorization"] == "Bearer k" and request.url.path.endswith("/responses")
        status, data = answers.get(body["reasoning"]["effort"], (200, {"output": []}))
        if status is None:
            raise httpx.ConnectError("down")
        return httpx.Response(status, json=data)

    return httpx.MockTransport(handler)


def _chosen(efforts, **more):
    d = oai.normal({"api_key": "k", "catalog": MODELS[:3], **more})
    return oai.choose(d, [{"id": "gpt-new", "efforts": efforts, "default_effort": efforts[0]}], "gpt-new")


def test_max_is_an_effort_and_keeps_its_place():
    assert oai.EFFORTS[-1] == "max"
    assert _chosen(["max", "none"])["models"][0]["efforts"] == ["none", "max"]


def test_an_effort_the_model_does_not_take_is_refused_with_what_it_takes():
    seen = []
    with pytest.raises(oai.OpenAIError) as e:
        asyncio.run(
            oai.check_efforts(_chosen(["minimal", "low"]), _provider({"minimal": (400, REFUSED)}, seen))
        )
    text = str(e.value)
    assert text.startswith(
        "gpt-new does not take the effort 'minimal'. It takes: none, low, medium, high, xhigh, max."
    )
    assert "k" not in text.split() and sorted(x[1] for x in seen) == ["low", "minimal"]
    assert {x[2] for x in seen} == {16}, "the check asks for a 16-token answer, nothing longer"


def test_efforts_the_provider_took_are_remembered_and_not_asked_again():
    seen = []
    no_credits = {
        "error": {"code": "credit_balance_exhausted", "type": "insufficient_quota", "message": "none"}
    }
    d = asyncio.run(oai.check_efforts(_chosen(["low", "high"]), _provider({"high": (429, no_credits)}, seen)))
    assert d["efforts_ok"] == {"gpt-new": ["low", "high"]}, "no credits still means OpenAI took the effort"
    again = oai.choose(
        d, [{"id": "gpt-new", "efforts": ["low", "high", "max"], "default_effort": "low"}], "gpt-new"
    )
    seen.clear()
    d = asyncio.run(oai.check_efforts(again, _provider({}, seen)))
    assert [x[1] for x in seen] == ["max"] and d["efforts_ok"]["gpt-new"] == ["low", "high", "max"]


def test_an_outage_or_a_server_without_responses_never_blocks_the_save():
    seen = []
    odd = {"low": (404, {"detail": "no such route"}), "high": (None, None), "max": (500, {"error": "boom"})}
    d = asyncio.run(oai.check_efforts(_chosen(["low", "high", "max"]), _provider(odd, seen)))
    assert d["efforts_ok"] == {} and len(seen) == 3, "nothing learned, nothing refused"
    other = {"error": {"param": "model", "message": "The model does not exist. Supported values are: 'x'."}}
    assert oai.refused_effort(400, other) is None and oai.refused_effort(200, REFUSED) is None
    assert oai.refused_effort(400, {"error": {"param": "reasoning.effort", "message": "no"}}) == []


def test_no_model_or_no_key_asks_nothing():
    d = oai.normal({"api_key": "k", "catalog": MODELS[:3]})
    assert asyncio.run(oai.check_efforts(d, _provider({}, []))) is d
    assert asyncio.run(oai.check_efforts({**_chosen(["low"]), "api_key": ""}, None))["models"]
