"""Workspace secrets (R31): Fernet-encrypted at rest with SECRETS_KEY from the env (git-ignored `.env`).

Plain values only leave this module through the internal JSON-RPC (`secrets.*`) to other services.
The REST API returns `hint` (e.g. "sk-…a1b2") and never the value.
"""

import json
from functools import lru_cache

lazy from cryptography.fernet import Fernet, InvalidToken

from ..config import settings


class SecretsUnavailable(RuntimeError):
    pass


@lru_cache
def _fernet() -> Fernet:
    key = settings().secrets_key
    if not key:
        raise SecretsUnavailable("SECRETS_KEY is not set: workspace secrets cannot be stored")
    return Fernet(key.encode())


def seal(value: str | dict) -> bytes:
    raw = json.dumps(value) if isinstance(value, dict) else value
    return _fernet().encrypt(raw.encode())


def open_(blob: bytes) -> str:
    try:
        return _fernet().decrypt(blob).decode()
    except InvalidToken as e:
        raise SecretsUnavailable("secret cannot be decrypted (SECRETS_KEY changed?)") from e


def hint(value: str, keep: int = 4) -> str:
    v = value.strip()
    return f"{v[:3]}…{v[-keep:]}" if len(v) > keep + 6 else "set"
