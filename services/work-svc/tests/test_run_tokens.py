"""Run tokens (R33) and NON_AGENTIC on the agent tool RPCs (R39). No database needed."""

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from app.config import settings
from app.main import app
from app.middleware import tokens
from app.utils import run_tokens
from doublea_common.jsonrpc import RpcError
from fastapi.testclient import TestClient

CLAIMS = run_tokens.RunClaims(uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), None)


@pytest.fixture(autouse=True)
def agentic(monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    monkeypatch.delenv("SERVICE_RPC_TOKEN", raising=False)


def test_round_trip():
    assert run_tokens.verify(run_tokens.mint(CLAIMS, "chat")) == CLAIMS


def _exp(kind: str) -> int:
    return jwt.decode(run_tokens.mint(CLAIMS, kind), options={"verify_signature": False})["exp"]


def test_code_runs_live_longer():
    assert _exp("code") - _exp("chat") >= 29 * 60


@pytest.mark.parametrize(
    "token",
    [
        "",
        "not-a-jwt",
        tokens.access_token(uuid.uuid4(), "member", uuid.uuid4())[0],  # a person's token is not a run token
        jwt.encode({"sub": str(uuid.uuid4()), "typ": "agent_run", "ws": str(uuid.uuid4()), "run": "x"},
                   "some-other-secret-0123456789-abcdef", algorithm="HS256"),  # fmt: skip
    ],
)
def test_bad_tokens_are_refused(token):
    with pytest.raises(RpcError) as e:
        run_tokens.verify(token)
    assert e.value.code == -32003


def test_expired_token_is_refused():
    s = settings()
    now = datetime.now(UTC)
    claims = {"sub": str(CLAIMS.agent_id), "typ": "agent_run", "ws": str(CLAIMS.workspace_id),
              "run": str(CLAIMS.run_id), "iss": s.jwt_issuer, "iat": now - timedelta(hours=2),
              "exp": now - timedelta(minutes=1)}  # fmt: skip
    with pytest.raises(RpcError, match="expired"):
        run_tokens.verify(jwt.encode(claims, s.jwt_secret, algorithm="HS256"))


def test_non_agentic_refuses_even_a_good_token(monkeypatch):
    token = run_tokens.mint(CLAIMS)
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    with pytest.raises(RpcError, match="NON_AGENTIC"):
        run_tokens.verify(token)


def call(method: str, **params) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    return TestClient(app).post("/rpc", json=body).json()


@pytest.mark.parametrize("flag", ["TRUE", "FALSE"])
def test_agent_rpcs_need_a_valid_token(monkeypatch, flag):
    monkeypatch.setenv("NON_AGENTIC", flag)
    for method, extra in (("issues.get", {"issue_id": str(uuid.uuid4())}), ("issues.list", {}),
                          ("issues.add_agent_comment", {"issue_id": str(uuid.uuid4()), "body": "x"}),
                          ("secrets.run_credentials", {"repository_id": str(uuid.uuid4())})):  # fmt: skip
        err = call(method, run_token="forged", **extra)["error"]
        assert err["code"] == -32003
        assert ("NON_AGENTIC" in err["message"]) == (flag == "TRUE")


def test_old_agent_id_form_is_gone():
    err = call("issues.get", issue_id=str(uuid.uuid4()), agent_id=str(uuid.uuid4()))["error"]
    assert err["code"] == -32602, "agents act only through run tokens now"
