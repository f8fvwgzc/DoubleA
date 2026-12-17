"""Saving or removing the OpenAI settings tells oce-svc (`models.sync`), so it reads them again at once."""

import asyncio
import uuid
from types import SimpleNamespace as NS

import pytest
from app.features import settings as feat
from app.models import SecretKind

WS = uuid.uuid4()


@pytest.fixture
def oce(monkeypatch):
    class Calls(list):
        pass

    calls = Calls()

    class Client:
        def __init__(self, timeout):
            calls.append(("timeout", timeout))

        async def call(self, method, params):
            calls.append((method, params))
            if getattr(Client, "fail", False):
                raise OSError("oce-svc down at http://secret-host")
            return {"ok": True}

    async def commit(*_a, **_k):
        calls.append(("commit",))

    async def get(*_a):
        return NS()

    monkeypatch.setattr(feat.clients, "oce", lambda timeout=120: Client(timeout))
    monkeypatch.setattr(feat.events, "commit", commit)
    monkeypatch.setattr(feat.WorkspaceOut, "model_validate", staticmethod(lambda w: w))
    monkeypatch.setattr(feat, "app_config", lambda: NS(non_agentic=False))
    calls.db = NS(get=get)
    calls.client = Client
    return calls


def test_openai_change_syncs_after_the_commit(oce):
    asyncio.run(feat._audit(oce.db, NS(), WS, {"settings": SecretKind.openai_api_key.value, "set": False}))
    assert oce == [("commit",), ("timeout", 15), ("models.sync", {"workspace_id": str(WS)})]


def test_github_app_change_does_not_sync(oce):
    asyncio.run(feat._audit(oce.db, NS(), WS, {"settings": SecretKind.github_app.value, "set": True}))
    assert oce == [("commit",)]


def test_oce_down_never_fails_the_save_and_logs_no_details(oce, caplog):
    oce.client.fail = True
    asyncio.run(feat._audit(oce.db, NS(), WS, {"settings": SecretKind.openai_api_key.value, "set": True}))
    assert oce[-1][0] == "models.sync"
    assert "secret-host" not in caplog.text and "OSError" in caplog.text


def test_non_agentic_skips_the_sync(oce, monkeypatch):
    monkeypatch.setattr(feat, "app_config", lambda: NS(non_agentic=True))
    asyncio.run(feat._audit(oce.db, NS(), WS, {"settings": SecretKind.openai_api_key.value, "set": False}))
    assert oce == [("commit",)]
