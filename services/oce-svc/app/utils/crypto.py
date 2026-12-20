"""Secrets of the control API at rest (R91): Fernet with OCE_SECRETS_KEY (SECRETS_KEY is used when it is not set).

Without a key nothing can be stored: saving a secret fails with a clear text instead of storing it readable.
A value leaves this module only to be sent to the service it belongs to. The API returns `hint` at most.
"""

import hashlib
from functools import lru_cache

lazy from cryptography.fernet import Fernet, InvalidToken

from ..config import settings


class SecretsUnavailable(RuntimeError):
    """No key, or a key that does not open what is stored."""


@lru_cache
def _fernet(key: str) -> Fernet:
    try:
        return Fernet(key.encode())
    except ValueError:
        raise SecretsUnavailable(
            "OCE_SECRETS_KEY is not a Fernet key (32 random bytes, URL-safe base64)"
        ) from None


def _key() -> str:
    key = settings().oce_secrets_key
    if not key:
        raise SecretsUnavailable("OCE_SECRETS_KEY is not set: oce-svc cannot store secrets")
    return key


def seal(value: str) -> str:
    return _fernet(_key()).encrypt(value.encode()).decode()


def reveal(blob: str) -> str:
    try:
        return _fernet(_key()).decrypt(blob.encode()).decode()
    except InvalidToken:
        raise SecretsUnavailable(
            "a stored secret cannot be opened: OCE_SECRETS_KEY was changed. Save the secret again"
        ) from None


def hint(value: str) -> str:
    v = value.strip()
    return f"…{v[-4:]}" if len(v) >= 12 else "set"


def digest(value: str) -> str:
    """sha256, for API keys: they are 32 random bytes, so a plain hash is enough."""
    return hashlib.sha256(value.encode()).hexdigest()
