"""A failed OpenClaw Enterprise call reaches people as what to do (runners/oce.explain), never with a key."""

import asyncio

import pytest
from app.runners import oce
from app.utils import occ

from . import fake_occ_chat as fc
from .fake_occ import FakeOcc
from .fake_run import AGENT, MODEL_KEY, install, make_ctx

PROVIDER_KEY = "sk-proj-" + "Z9y8X7w6V5u4T3s2R1q0" * 2


def err(status: int, code: str, message: str = "m", request_id: str | None = None) -> occ.OccError:
    return occ.OccError(status, code, message, request_id)


@pytest.mark.parametrize(
    ("status", "code", "want"),
    [
        (401, "UNAUTHENTICATED", "OCC_API_KEY refused: run make oce-key, then restart oce-svc"),
        (403, "FORBIDDEN", "operate on the Agent): run make oce-key, then restart oce-svc"),
        (404, "NOT_FOUND", "being recreated"),
        (408, "REQUEST_TIMEOUT", "too large"),
        (413, "PAYLOAD_TOO_LARGE", "too large"),
        (501, "NOT_IMPLEMENTED", "cannot chat over HTTP"),
        (502, "BAD_GATEWAY", "cut off"),
        (502, "STREAM_CUT", "send it again"),
        (502, "CONNECTION_LOST", "cut off"),
        (503, "DEPENDENCY_UNAVAILABLE", "stopped or still deploying: try again in a minute"),
        (504, "TIMEOUT", "did not answer in time: send it again"),
    ],
)
def test_each_status_says_what_to_do(status, code, want):
    assert want in oce.explain(err(status, code, "The platform request could not be completed."))


def test_no_credits_says_add_credits():
    for status, code, message in [
        (200, "AGENT_ERROR", "You exceeded your current quota, please check your plan and billing details."),
        (429, "insufficient_quota", "quota"),  # a native error passed through with its status
        (200, "AGENT_ERROR", "credit_balance_exhausted"),
    ]:
        assert oce.explain(err(status, code, message)) == oce.CREDITS
    assert "platform.openai.com (Billing)" in oce.CREDITS


def test_a_refused_provider_key_is_not_the_occ_key():
    assert oce.explain(err(200, "AGENT_ERROR", "Incorrect API key provided: sk-ab***cd.")) == oce.WRONG_KEY
    assert oce.explain(err(401, "invalid_api_key", "bad key")) == oce.WRONG_KEY, "native 401 passed through"
    assert "Organization settings" in oce.WRONG_KEY
    assert oce.explain(err(401, "UNAUTHENTICATED", "The caller did not provide valid credentials.")) == (
        oce.BY_STATUS[401]
    )


def test_a_401_from_the_provider_is_a_wrong_key_but_the_digits_alone_are_not():
    """EXPLAIN-401-SUBSTRING: a token count or a request id that holds 401 is not an HTTP 401."""
    assert oce.explain(err(200, "AGENT_ERROR", "401 Unauthorized")) == oce.WRONG_KEY
    assert oce.explain(err(200, "AGENT_ERROR", "provider answered HTTP 401")) == oce.WRONG_KEY
    assert oce.explain(err(200, "AGENT_ERROR", "request failed with status code 401")) == oce.WRONG_KEY
    too_long = ("This model's maximum context length is 400000 tokens. However, your messages resulted in "
                "401523 tokens.")  # fmt: skip
    assert oce.explain(err(200, "AGENT_ERROR", too_long)) == f"the agent failed: {too_long}"
    assert oce.explain(err(200, "AGENT_ERROR", "tool failed (req_8401a)")).startswith("the agent failed")
    assert oce.explain(err(200, "AGENT_ERROR", "the run took 401 seconds")).startswith("the agent failed")


def test_rate_limits_and_the_key_pause():
    assert oce.explain(err(429, "RATE_LIMITED", "slow")) == oce.RATE_LIMITED
    assert oce.explain(err(200, "AGENT_ERROR", "Rate limit reached for gpt-a")) == oce.RATE_LIMITED
    paused = 'Inline API key for provider "dw" is temporarily disabled after a provider auth/billing failure.'
    assert oce.explain(err(200, "AGENT_ERROR", paused)) == oce.PAUSED


def test_other_errors_keep_occs_text():
    assert oce.explain(err(200, "AGENT_ERROR", "boom")) == "the agent failed: boom"
    out = oce.explain(err(500, "INTERNAL_ERROR", "The platform request could not be completed.", "req_1"))
    assert "INTERNAL_ERROR" in out and "req_1" in out
    assert oce.explain(err(502, "BAD_RESPONSE", "OCC_URL did not answer like OpenClaw Enterprise")) == (
        "OCC_URL did not answer like OpenClaw Enterprise"
    )


def test_not_connected_passes_through():
    assert oce.explain(occ.NotConnected()) == occ.NOT_REACHABLE
    assert oce.explain(occ.NotConnected(occ.OFF)) == occ.OFF
    assert oce.NotConnected is occ.NotConnected


def test_no_key_reaches_the_person(monkeypatch):
    """An agent error that echoes keys: the OpenAI key, the workspace's own key (any shape) and OCC_API_KEY are
    masked before explain() sees them (utils/occ.py; the runner passes the workspace key as a secret)."""
    install(monkeypatch)
    fake = FakeOcc().install()
    try:
        fake.agents[AGENT] = {"id": AGENT, "activeRevisionId": "rev_1", "desiredRuntimeState": "running"}
        fake.chat_scripts[AGENT] = [
            [fc.error(f"upstream echoed {PROVIDER_KEY}, {MODEL_KEY} and {occ.TEST_KEY}")]
        ]
        with pytest.raises(RuntimeError) as e:
            asyncio.run(oce.execute(make_ctx()))
    finally:
        FakeOcc.uninstall()
    text = str(e.value)
    assert text.startswith("the agent failed:")
    assert PROVIDER_KEY not in text and MODEL_KEY not in text and occ.TEST_KEY not in text
