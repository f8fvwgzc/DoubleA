from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from doublea_common import non_agentic


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    database_url: str = "postgresql+asyncpg://doublea:doublea@localhost:5432/doublea"
    redis_url: str = "redis://localhost:6379/0"

    jwt_secret: str = Field(default="dev-only-change-me", min_length=16)
    jwt_issuer: str = "doublea-work-svc"
    access_token_minutes: int = 60 * 8
    role_selection_minutes: int = 5

    # Pluggable auth: comma list of enabled providers. "local" today; "entra" later.
    auth_providers: str = "local"

    # Seeded first user: platform_admin + workspace_owner of the default workspace.
    admin_email: str | None = None
    admin_password: str | None = None

    context_svc_url: str = "http://context-svc:8000"
    oce_svc_url: str = "http://oce-svc:8000"

    minio_endpoint: str = "minio:9000"
    minio_access_key: str | None = None
    minio_secret_key: str | None = None
    minio_bucket: str = "doublea-attachments"

    @property
    def non_agentic(self) -> bool:
        return non_agentic()


@lru_cache
def settings() -> Settings:
    return Settings()
