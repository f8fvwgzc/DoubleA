"""Settings from the environment (repo-root .env, passed by `uv run --env-file`)."""

import os
from functools import lru_cache
from pathlib import Path

from doublea_common import non_agentic
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_HERE = Path(__file__).resolve()
ROOT = (
    _HERE.parents[3] if len(_HERE.parents) > 4 else _HERE.parents[1]
)  # the repository's root; /srv in the image


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    # Postgres: same server as work-svc, own role + schema `oce` (R38).
    pg_host: str = "127.0.0.1"
    pg_port: int = 5442
    pg_db: str = "doublea"
    oce_pg_user: str = "oce"
    oce_pg_password: str = ""
    database_url_override: str | None = Field(default=None, alias="OCE_DATABASE_URL")

    redis_host: str = "127.0.0.1"
    redis_port: int = 6389
    redis_url_override: str | None = Field(
        default=None, alias="OCE_REDIS_URL"
    )  # with a password or TLS (rediss://)

    work_svc_url: str = "http://127.0.0.1:8100"
    context_svc_url: str = "http://127.0.0.1:8101"

    # Local fallback when the workspace has not configured OpenAI (R43, plan u5-model-router.md)
    openai_api_key: str = ""
    openai_base_url: str = ""  # default https://api.openai.com/v1
    openai_models: str = "gpt-5.6-terra"  # id[:effort|effort…],… — the only models the fallback may use

    # OpenClaw Enterprise control plane (R88, R90, docs/oce.md): written to .env by `make oce-key`, never logged.
    # They are read once per process: after `make oce-key` stop and start oce-svc.
    occ_url: str = ""  # e.g. http://127.0.0.1:3000
    occ_api_key: str = ""  # sent only as the x-api-key header (utils/occ.py)
    oce_console_url: str = ""  # where a browser opens the OCE Console; empty = OCC_URL
    oce_max_running_agents: int = (
        2  # Agents running at once, all workspaces (a pod requests 2560Mi; 2 at 12 GiB)
    )
    # An unused Agent is stopped after this. The old name OCE_VARIANT_IDLE_S is still read.
    oce_agent_idle_s: int = Field(
        default=1800, validation_alias=AliasChoices("OCE_AGENT_IDLE_S", "OCE_VARIANT_IDLE_S")
    )
    oce_deploy_wait_s: int = 300  # a run waits this long for a free slot and its Agent's deploy together
    oce_deploy_timeout_s: int = 900  # a deploy still not done after this counts as failed
    oce_chat_history: str = "label"  # label (OCC keeps the session per label) | replay (whole transcript)
    oce_reconcile_s: int = 600  # how often every workspace is synced into OCE again

    # Codex sandbox (docs/codex.md): one container per code run.
    sandbox_image: str = "doublea-sandbox:0.177.4"
    oce_runs_dir: str = ".data/oce-runs"
    oce_mcp_url: str = "http://host.docker.internal:8102/mcp"
    sandbox_cpus: str = "2"
    sandbox_memory: str = "4g"
    sandbox_max_cpus: str = ""  # the most a control namespace's sandbox may ask for; empty = the two above
    sandbox_max_memory: str = ""
    sandbox_disk: str = "5g"  # a run's folder with its checkout; a larger one ends the run. Empty: no limit
    # Docker default + user namespaces, so Codex's own sandbox (bubblewrap) can start inside (R87)
    sandbox_seccomp: str = "infra/local/sandbox/seccomp.json"
    # Full command override (JSON list) for tests or k8s; placeholders {run} {dir} {image}.
    codex_cmd: str | None = None

    # Where a code run's sandbox starts (docs/codex.md): `docker` on this host, or `kubernetes`: one Pod per run in
    # SANDBOX_NAMESPACE that mounts the claim SANDBOX_CLAIM, which is also this service's OCE_RUNS_DIR (R91).
    sandbox_driver: str = Field(default="docker", pattern="^(docker|kubernetes)$")
    sandbox_images: str = (
        ""  # images (patterns, comma list) a namespace's sandbox may name besides SANDBOX_IMAGE
    )
    sandbox_namespace: str = "oce-svc"  # the namespace of oce-svc itself: a claim belongs to one namespace
    sandbox_claim: str = "oce-runs"
    sandbox_service_account: str = "oce-sandbox"
    sandbox_pull_secret: str = ""  # imagePullSecret of the sandbox Pods
    sandbox_colocate: bool = False  # TRUE: on the node of oce-svc, for a ReadWriteOnce claim
    sandbox_request_cpu: str = "250m"
    sandbox_request_memory: str = "512Mi"
    oce_model_proxy_url: str = ""  # oce-svc as a sandbox Pod reaches it; default: the origin of OCE_MCP_URL

    # Control API /v1 (R91, docs/OCE-API.md). Empty OCE_ADMIN_KEY = the API is off.
    oce_admin_key: str = ""  # secret, 32+ characters: the installation admin's x-api-key
    oce_secrets_key: str = Field(  # secret, a Fernet key: encrypts the secrets saved through the API
        default="", validation_alias=AliasChoices("OCE_SECRETS_KEY", "SECRETS_KEY")
    )
    oce_bootstrap_file: str = ""  # YAML applied at start (docs/OCE-API.md#bootstrap)
    # Hosts that configured URLs may name although they are private or plain http, e.g. `*.svc.cluster.local`
    oce_egress_allow_hosts: str = ""
    authz_url: str = ""  # the installation's authz-svc; a namespace can have its own
    authz_token: str = ""  # secret: sent to it as a bearer token
    authz_on_error: str = Field(default="deny", pattern="^(deny|ask)$")
    # Limits a namespace gets when it sets none
    oce_max_tasks_per_group: int = 20
    oce_max_parallel_tasks: int = 4
    oce_max_active_groups: int = 20
    oce_max_queued_runs: int = 200  # runs of a namespace that wait for their start; above it `ask` gets 429
    oce_max_streams: int = 200  # open event streams of this instance; above it a new one gets 429
    slack_api_url: str = "https://slack.com/api"  # GovSlack: https://slack-gov.com/api
    oce_task_tick_s: float = 2.0  # how often the loops look at live groups, schedules and messages
    oce_task_keep_days: int = 7  # the checkouts of a finished task group are deleted after this

    # Scheduler (R54)
    oce_workers: int = 4
    max_runs_per_workspace: int = 4
    approval_timeout_s: int = 900
    run_token_ttl_s: int = 1800

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return (
            f"postgresql+asyncpg://{self.oce_pg_user}:{self.oce_pg_password}"
            f"@{self.pg_host}:{self.pg_port}/{self.pg_db}"
        )

    @property
    def redis_url(self) -> str:
        if self.redis_url_override:
            return self.redis_url_override
        return f"redis://{self.redis_host}:{self.redis_port}/0"

    @property
    def runs_dir(self) -> Path:
        p = Path(self.oce_runs_dir)
        return p if p.is_absolute() else ROOT / p

    @property
    def model_proxy_url(self) -> str:
        return (self.oce_model_proxy_url or self.oce_mcp_url.removesuffix("/mcp")).rstrip(
            "/"
        ) + "/sandbox/openai/v1"

    @property
    def seccomp_path(self) -> Path:
        p = Path(self.sandbox_seccomp)
        return p if p.is_absolute() else ROOT / p

    @property
    def standalone(self) -> bool:
        """No work-svc beside this service (WORK_SVC_URL is empty): only control namespaces exist."""
        return not self.work_svc_url.strip()

    @property
    def console_url(self) -> str:
        """The OCE Console's origin, for links: OCE_CONSOLE_URL, else OCC_URL ('' when neither is set)."""
        return (self.oce_console_url or self.occ_url).rstrip("/")

    @property
    def non_agentic(self) -> bool:
        return non_agentic()

    @property
    def instance(self) -> str:
        return f"{os.uname().nodename}:{os.getpid()}"


@lru_cache
def settings() -> Settings:
    return Settings()
