"""Settings from the environment (repo-root .env, passed by `uv run --env-file`)."""

from functools import lru_cache

from doublea_common import non_agentic
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    pg_host: str = "127.0.0.1"
    pg_port: int = 5442
    pg_user: str = "doublea"
    pg_password: str = ""
    pg_db: str = "doublea"
    database_url_override: str | None = Field(default=None, alias="DATABASE_URL")

    redis_host: str = "127.0.0.1"
    redis_port: int = 6389

    jwt_secret: str = Field(default="dev-only-change-me-please", min_length=16)
    jwt_issuer: str = "doublea-work-svc"
    access_token_minutes: int = 60 * 8
    role_selection_minutes: int = 5
    auth_providers: str = "local"  # "local", "entra" (Microsoft Entra ID; also needs ENTRA_* settings)
    public_url: str = "http://doublea.localhost:8080"  # the app through the ingress (R41)

    context_svc_url: str = "http://127.0.0.1:8101"
    context_sync: bool = True  # push events to context-svc (R27)
    secrets_key: str | None = None  # Fernet key for workspace_secrets (R31)
    oce_svc_url: str = "http://127.0.0.1:8102"
    # OpenAI dev fallback when a workspace has no OpenAI settings (same .env values oce-svc reads). Never logged.
    openai_api_key: SecretStr = SecretStr("")
    openai_base_url: str = ""
    openai_models: str = ""  # id[:effort|effort…],…
    openai_transcribe_model: str = "gpt-transcribe"  # voice notes (R82)
    openai_realtime_model: str = "gpt-realtime-2.1"  # live voice (R82); gpt-realtime-2 shuts down 2027-06-01

    minio_host: str = "127.0.0.1"
    minio_port: int = 9100
    minio_access_key: str | None = None
    minio_secret_key: str | None = None
    minio_bucket: str = "doublea-attachments"

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return f"postgresql+asyncpg://{self.pg_user}:{self.pg_password}@{self.pg_host}:{self.pg_port}/{self.pg_db}"

    @property
    def redis_url(self) -> str:
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    @property
    def minio_endpoint(self) -> str:
        return f"{self.minio_host}:{self.minio_port}"

    @property
    def non_agentic(self) -> bool:
        return non_agentic()


@lru_cache
def settings() -> Settings:
    return Settings()
