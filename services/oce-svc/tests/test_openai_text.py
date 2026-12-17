"""utils/openai_text.respond (R90): the prompt improver's one OpenAI call. OpenAI is an httpx.MockTransport."""

import asyncio
import json
import logging
from types import SimpleNamespace as NS

import httpx
import pytest
from app.runners import oce
from app.utils import openai_text
from doublea_common.jsonrpc import RpcError

KEY = "gsk_custom-provider-key-0123456789"  # not shaped like an OpenAI key: only the exact value can mask it
ROUTE = NS(model="gpt-a", effort="low", api_key=KEY, base_url="https://llm.test/v1")


def answer(*texts: str) -> dict:
    """A Responses API answer: one reasoning item, then a message with these text parts."""
    parts = [{"type": "output_text", "text": t, "annotations": []} for t in texts]
    return {"id": "resp_1", "status": "completed",
            "output": [{"type": "reasoning", "summary": []}, {"type": "message", "content": parts}]}  # fmt: skip


def failure(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "type": code, "message": message}})


@pytest.fixture
def openai(monkeypatch):
    """`openai.reply` is what OpenAI answers next: a Response, an exception to raise, or a dict (200)."""
    state = NS(requests=[], reply=answer("ok"))

    def handler(request: httpx.Request) -> httpx.Response:
        state.requests.append(request)
        if isinstance(state.reply, Exception):
            raise state.reply
        return (
            state.reply if isinstance(state.reply, httpx.Response) else httpx.Response(200, json=state.reply)
        )

    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    monkeypatch.setattr(openai_text, "_transport", httpx.MockTransport(handler))
    return state


def respond(route=ROUTE) -> str:
    return asyncio.run(openai_text.respond(route, "be brief", "describe", timeout_s=5))


def refused(route=ROUTE) -> RpcError:
    with pytest.raises(RpcError) as e:
        respond(route)
    assert e.value.code == -32013, "work-svc answers 503"
    assert KEY not in e.value.message
    return e.value


def test_one_request_with_the_workspace_key_and_the_text_back(openai):
    openai.reply = answer('{"name": ', '"Rex"}')
    assert respond() == '{"name": "Rex"}'
    (req,) = openai.requests
    assert str(req.url) == "https://llm.test/v1/responses" and req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert body == {"model": "gpt-a", "instructions": "be brief", "input": "describe", "store": False,
                    "max_output_tokens": openai_text.MAX_OUTPUT_TOKENS, "reasoning": {"effort": "low"}}  # fmt: skip
    assert KEY not in req.content.decode(), "the key travels in the header only"


def test_a_model_without_efforts_sends_no_reasoning(openai):
    respond(NS(model="gpt-c", effort=None, api_key=KEY, base_url="https://llm.test/v1"))
    assert "reasoning" not in json.loads(openai.requests[0].content)


def test_no_credits_is_the_runners_message(openai):
    """OpenAI sends no credits as a 429: it must not read as a rate limit."""
    quota = "You exceeded your current quota, please check your plan and billing details."
    openai.reply = failure(429, "insufficient_quota", quota)
    assert refused().message == openai_text.CREDITS
    assert openai_text.CREDITS is oce.CREDITS, "one text for the improver and for a chat"


def test_a_wrong_key_and_a_rate_limit(openai):
    openai.reply = failure(401, "invalid_api_key", f"Incorrect API key provided: {KEY}")
    assert refused().message == openai_text.WRONG_KEY is oce.WRONG_KEY
    openai.reply = httpx.Response(401, text="Unauthorized")  # a proxy page without OpenAI's error body
    assert refused().message == openai_text.WRONG_KEY
    openai.reply = failure(429, "rate_limit_exceeded", "Rate limit reached for gpt-a")
    assert refused().message == openai_text.RATE_LIMITED is oce.RATE_LIMITED


def test_another_error_keeps_the_text_but_never_the_key(openai, caplog):
    caplog.set_level(logging.DEBUG)
    openai.reply = failure(500, "server_error", f"upstream echoed Bearer {KEY} and failed")
    e = refused()
    assert e.message.startswith("OpenAI answered 500:") and "failed" in e.message
    openai.reply = httpx.Response(502, text=f"<html>bad gateway {KEY}</html>")
    assert "OpenAI answered 502" in refused().message
    assert KEY not in caplog.text, "no log line holds the key"


def test_not_reachable_and_too_slow(openai):
    openai.reply = httpx.ConnectError("no route")
    assert refused().message == openai_text.NOT_REACHABLE
    openai.reply = httpx.ReadTimeout("slow")
    assert refused().message == openai_text.TOO_SLOW


def test_an_answer_without_text_or_json(openai):
    openai.reply = {"id": "resp_1", "status": "incomplete", "output": [{"type": "reasoning", "summary": []}]}
    assert refused().message == openai_text.NO_TEXT
    openai.reply = httpx.Response(200, text="<html>welcome</html>")
    assert "did not answer with JSON" in refused().message


def test_non_agentic_makes_no_call(openai, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    with pytest.raises(RpcError, match="NON_AGENTIC") as e:
        respond()
    assert e.value.code == -32003 and openai.requests == []


def test_an_effort_the_model_does_not_take_says_what_to_change(openai):
    """gpt-6-luna has no `minimal`: the admin is told where to change it, not shown OpenAI's raw 400."""
    msg = ("Unsupported value: 'minimal' is not supported with the 'gpt-a' model. "
           "Supported values are: 'none', 'low', 'medium', 'high', 'xhigh', and 'max'.")  # fmt: skip
    openai.reply = httpx.Response(400, json={"error": {"code": "unsupported_value", "type": "invalid_request_error",
                                                       "param": "reasoning.effort", "message": msg}})  # fmt: skip
    said = refused().message
    assert f"{ROUTE.model} does not take the effort '{ROUTE.effort}'." in said
    assert "It takes: none, low, medium, high, xhigh, max." in said
    assert "Organization settings → Models agents may use" in said and "OpenAI answered" not in said
    openai.reply = httpx.Response(
        400, json={"error": {"code": "invalid_value", "param": "input", "message": "bad"}}
    )
    assert refused().message.startswith("OpenAI answered 400"), "another 400 keeps its own text"
