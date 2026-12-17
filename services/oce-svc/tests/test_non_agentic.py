"""NON_AGENTIC (R39) both ways: TRUE refuses every route; FALSE lets calls through to their own checks.

The app is used without its lifespan, so no database, worker or OpenClaw Enterprise is needed. With TRUE the OCC
client refuses before any I/O, so even a direct call never reaches OpenClaw Enterprise, and the prompt improver's
direct OpenAI call (utils/openai_text.py) is refused before any request.
"""

import asyncio
import uuid
from types import SimpleNamespace as NS

import httpx
import pytest
from app.features import registry
from app.main import app
from app.runners import oce
from app.runners.base import Control
from app.utils import models, occ, openai_text
from doublea_common.jsonrpc import RpcError
from fastapi.testclient import TestClient


def rpc(c: TestClient, method: str) -> dict:
    return c.post("/rpc", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": {}}).json()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVICE_RPC_TOKEN", raising=False)
    return TestClient(app)


def test_true_refuses_everything(client, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    for method in ("agents.list", "agents.upsert", "agents.disable", "agents.enhance_prompt", "models.sync",
                   "system.status", "runs.start"):  # fmt: skip
        assert rpc(client, method)["error"]["code"] == -32003, method
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 403
    assert client.get(f"/v1/runs/{uuid.uuid4()}/events").status_code == 403
    assert client.get("/healthz").json() == {"ok": True, "non_agentic": True}


def test_missing_flag_is_non_agentic(client, monkeypatch):
    monkeypatch.delenv("NON_AGENTIC", raising=False)
    assert rpc(client, "agents.list")["error"]["code"] == -32003


def test_false_passes_the_flag_gate(client, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    assert rpc(client, "no.such.method")["error"]["code"] == -32601, "reaches the method table"
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r.status_code == 401, "then the per-run key check"
    assert client.get("/mcp").status_code == 405


def test_service_token_when_set(client, monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "FALSE")
    monkeypatch.setenv("SERVICE_RPC_TOKEN", "s3cret-service-token")
    assert rpc(client, "agents.list")["error"]["code"] == -32003
    assert client.get(f"/v1/runs/{uuid.uuid4()}/events").status_code == 403


def test_true_keeps_openclaw_enterprise_off(monkeypatch):
    monkeypatch.setenv("NON_AGENTIC", "TRUE")
    occ.use_transport(None)  # the real client from settings, never a test transport
    route = NS(agent_id="agt_123e4567-e89b-42d3-a456-426614174000", revision=None, api_key="k", model="m",
               effort=None, base_url="http://openai.invalid/v1")  # fmt: skip
    ctx = NS(route=route, prompt=NS(system="s", input="hi"), tools=[], session_key="ws:w:agent:a:r", trigger={},
             control=Control(uuid.uuid4()), output=[], run_id=uuid.uuid4())  # fmt: skip
    with pytest.raises(oce.NotConnected, match="NON_AGENTIC"):
        asyncio.run(oce.execute(ctx))
    sent = []
    monkeypatch.setattr(openai_text, "_transport", httpx.MockTransport(lambda r: sent.append(r)))
    with pytest.raises(RpcError, match="NON_AGENTIC"):
        asyncio.run(openai_text.respond(route, "i", "t"))
    assert sent == [], "the improver never calls OpenAI"

    async def conf(_ws):
        return {"models": []}

    monkeypatch.setattr(models, "workspace_conf", conf)
    for ws in (None, "01a27ee6-dd07-7604-8665-5af59696ae24"):  # no store, no OCC: the status still answers
        out = asyncio.run(registry.system_status(ws))
        assert out["oce"]["connected"] is False and out["oce"]["health"] == occ.OFF and out["agents"] == []
        assert out["oce"]["namespace"] is None
    assert occ.client()._http is None, "no connection was ever opened"
