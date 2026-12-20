"""Every test starts without control namespaces (R91): each workspace is work-svc's, and nothing asks Postgres."""

import pytest
from app.utils import spaces


@pytest.fixture(autouse=True)
def no_spaces(monkeypatch):
    async def get(_):
        return None

    async def shared(_db, keys):
        return set(keys)

    monkeypatch.setattr(spaces, "get", get)
    monkeypatch.setattr(spaces, "shared", shared)
