"""Dev defaults (built-in JWT_SECRET, no SERVICE_RPC_TOKEN) need DOUBLEA_DEV=TRUE and a local PUBLIC_URL."""

import pytest
from app.config import DEV_JWT_SECRET, Settings, is_local_url
from pydantic import ValidationError

STRONG = "x" * 64
TOKEN = "t" * 32
PROD = "https://app.example.com"
LOCAL = "http://doublea.localhost:8080"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    # The repo .env (uv run --env-file) must not decide these tests.
    for k in ("DOUBLEA_DEV", "PUBLIC_URL", "JWT_SECRET", "SERVICE_RPC_TOKEN"):
        monkeypatch.delenv(k, raising=False)


@pytest.mark.parametrize(
    "url", [LOCAL, "http://localhost:5173", "http://127.0.0.1:8100", "http://[::1]:8100"]
)
def test_local_urls(url):
    assert is_local_url(url)


@pytest.mark.parametrize(
    "url",
    [
        PROD,
        "https://localhost.example.com",
        "https://evil-localhost.com",
        "http://doublea.test",
        "",
        "not a url",
    ],
)
def test_non_local_urls(url):
    assert not is_local_url(url)


def test_local_dev_allows_defaults():
    s = Settings(doublea_dev=True, public_url=LOCAL)
    assert s.jwt_secret == DEV_JWT_SECRET


def test_dev_flag_from_env(monkeypatch):
    monkeypatch.setenv("DOUBLEA_DEV", "TRUE")
    assert Settings().doublea_dev is True


def test_no_dev_flag_fails_closed_even_on_default_url():
    """A deploy that sets nothing (default PUBLIC_URL is local) must not start with dev defaults."""
    with pytest.raises(ValidationError, match="DOUBLEA_DEV is not TRUE"):
        Settings()


def test_dev_flag_with_public_url_refuses_dev_jwt_secret():
    with pytest.raises(ValidationError, match="JWT_SECRET must be a random value"):
        Settings(doublea_dev=True, public_url=PROD, service_rpc_token=TOKEN)


@pytest.mark.parametrize("token", ["", "   ", "short"])
def test_missing_or_weak_rpc_token_refused(token):
    with pytest.raises(ValidationError, match="SERVICE_RPC_TOKEN must be set"):
        Settings(public_url=PROD, jwt_secret=STRONG, service_rpc_token=token)


def test_short_jwt_secret_refused():
    with pytest.raises(ValidationError, match="JWT_SECRET must be a random value"):
        Settings(public_url=PROD, jwt_secret="s" * 20, service_rpc_token=TOKEN)


def test_error_never_echoes_secrets():
    with pytest.raises(ValidationError) as e:
        Settings(public_url=PROD, jwt_secret=DEV_JWT_SECRET, service_rpc_token="tok-SECRET-probe")
    text = str(e.value)
    assert "input_value" not in text and "tok-SECRET-probe" not in text


@pytest.mark.parametrize("dev", [False, True])
def test_real_secrets_start_anywhere(dev):
    s = Settings(doublea_dev=dev, public_url=PROD, jwt_secret=STRONG, service_rpc_token=TOKEN)
    assert s.service_rpc_token.get_secret_value() == TOKEN
