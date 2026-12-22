"""What `/v1` takes (docs/OCE-API.md). Every body is closed: an unknown field is refused, so a typo never passes
silently. Fields named `*_key`, `token` and `secret` are write-only: no answer returns them."""

import math
import re
from typing import Annotated, Any, Literal, get_args

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    TypeAdapter,
    field_validator,
    model_validator,
)

from ..utils.redact import MIN_SECRET

Key = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,58}[a-z0-9]$", max_length=60)]
ServiceKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,22}[a-z0-9]$", max_length=24)]
KEY, SERVICE_KEY = TypeAdapter(Key), TypeAdapter(
    ServiceKey
)  # for keys that come outside a body (bootstrap.py)
ToolName = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,35}$")]
ToolPattern = Annotated[
    str, StringConstraints(pattern=r"^(\*|[a-z0-9_-]+|[a-z0-9-]+\.(\*|[a-z0-9_]+))$", max_length=80)
]
Effort = Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"]
Url = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=500)]
ModelId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,118}$")]
HEADER = re.compile(r"^[A-Za-z0-9-]{1,60}$")
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")
PARAM = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)\}")
RESERVED_HEADERS = {"host", "content-length", "content-type", "transfer-encoding", "connection", "cookie"}
METHODS = Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
RESERVED_CLIENTS = {"admin", "bootstrap"}  # who OCE_ADMIN_KEY and the bootstrap file are in the audit log
Labels = Annotated[
    dict[Annotated[str, StringConstraints(max_length=60)], Annotated[str, StringConstraints(max_length=200)]],
    Field(max_length=30, description="e.g. team, project"),
]


def _git_ref(v: str) -> str:
    if ".." in v or "//" in v or v.endswith(("/", ".lock", ".")):
        raise ValueError("not a branch, tag or commit name")
    return v


GitRef = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$"), AfterValidator(_git_ref)
]


def storable(value: Any) -> Any:
    """Postgres takes no NUL character, no half of a surrogate pair and no NaN or Infinity, also deep in a JSON value:
    ValueError."""
    todo = [value]
    while todo:
        match todo.pop():
            case str() as text:
                if "\0" in text:
                    raise ValueError("must not hold a NUL character")
                if not text.isascii():
                    text.encode()  # UnicodeEncodeError is a ValueError
            case float() as number if not math.isfinite(number):
                raise ValueError("must not hold NaN or Infinity")
            case dict() as some:
                todo += [*some, *some.values()]
            case list() as some:
                todo += some
    return value


def _secret(v: SecretStr | None) -> SecretStr | None:
    """A blank one counts as not sent. One that is too short could not be cut out of answers and logs, and one with a
    line break or another control character could not be sent in a header."""
    text = v.get_secret_value().strip() if v else ""
    if text and len(text) < MIN_SECRET:
        raise ValueError(f"a secret needs {MIN_SECRET} characters or more")
    if CONTROL.search(text):
        raise ValueError("a secret must not hold control characters")
    return SecretStr(storable(text)) if text else None


Secret = Annotated[SecretStr | None, AfterValidator(_secret)]


class In(BaseModel):
    model_config = ConfigDict(extra="forbid")

    @field_validator("*")
    @classmethod
    def _storable(cls, value: Any) -> Any:
        return storable(value)


# ---- installation ----
class ClientIn(In):
    name: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{1,78}$")]
    scopes: list[Literal["read", "run", "configure", "admin"]] = Field(min_length=1)
    namespaces: list[Key] | None = Field(default=None, description="null: every namespace")

    @field_validator("name")
    @classmethod
    def _free(cls, v: str) -> str:
        if v.lower() in RESERVED_CLIENTS:
            raise ValueError(f"'{v}' is the name of oce-svc's own caller: choose another name")
        return v


# ---- namespaces ----
class Limits(In):
    max_tasks_per_group: int | None = Field(default=None, ge=1, le=1000)
    max_parallel_tasks: int | None = Field(default=None, ge=1, le=200)
    max_active_groups: int | None = Field(default=None, ge=1, le=1000)
    max_running_runs: int | None = Field(default=None, ge=1, le=400)


class ModelIn(In):
    id: ModelId
    efforts: list[Effort] = []
    default_effort: Effort | None = None

    @model_validator(mode="after")
    def _known(self):
        if self.default_effort and self.default_effort not in self.efforts:
            raise ValueError("default_effort must be one of efforts")
        return self


class OpenAIIn(In):
    api_key: Secret = Field(default=None, description="not sent: the stored key is kept")
    base_url: Url | None = Field(
        default=None,
        description="needs an own api_key; default: the installation's OPENAI_BASE_URL, else https://api.openai.com/v1",
    )
    models: list[ModelIn] | None = Field(default=None, max_length=50)
    default_model: ModelId | None = None
    verify_key: bool = Field(
        default=True, alias="verify", description="ask the endpoint if the key works first"
    )

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


Action = Literal["run.start", "task_group.create", "tool.call", "codex.command", "codex.file_change"]


class AuthzIn(In):
    url: Url = Field(description="POST target, AuthZEN access evaluation")
    token: Secret = Field(
        default=None,
        description="sent as Authorization: Bearer; not sent: the stored one is kept. With another host in `url`"
        " send it again, or null for an authz-svc without one",
    )
    timeout_s: float = Field(default=5, ge=0.5, le=30)
    on_error: Literal["deny", "ask"] = "deny"
    actions: list[Action] = Field(default=list(get_args(Action)), description="which actions are asked about")


class NamespaceIn(In):
    key: Key
    name: str = Field(default="", max_length=200)
    labels: Labels = {}
    limits: Limits | None = None
    openai: OpenAIIn | None = None
    authz: AuthzIn | None = None


class NamespacePatch(In):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    labels: Labels | None = None
    limits: Limits | None = Field(
        default=None,
        description="admin only. Send all limits: one that is not sent goes back to the installation's",
    )


# ---- what a namespace holds ----
class Profile(In):
    role: str = Field(min_length=1, max_length=20_000)
    goals: list[str] = []
    do: list[str] = []
    dont: list[str] = []
    output_format: str = ""
    examples: list[dict[str, str]] = []


class AgentIn(In):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    instructions: str | None = Field(
        default=None, max_length=50_000, description="plain text; or use profile"
    )
    profile: Profile | None = None
    skills: list[Key] = Field(default=[], max_length=30)
    model: ModelId | None = None
    effort: Effort | None = None
    tools: list[ToolPattern] = Field(
        default=[], max_length=100, description="web_search, billing.*, billing.get"
    )
    plugins: list[Key] = Field(default=[], max_length=20, description="Codex plugins, for code tasks")

    @model_validator(mode="after")
    def _one_prompt(self):
        if self.instructions and self.profile:
            raise ValueError("send instructions or profile, not both")
        return self


class SkillIn(In):
    name: str = Field(default="", max_length=200)
    description: str = Field(default="", max_length=2000)
    body: str | None = Field(default=None, max_length=100_000, description="markdown")
    skill_md: str | None = Field(
        default=None, max_length=100_000, description="a whole SKILL.md with front matter"
    )

    @model_validator(mode="after")
    def _one_body(self):
        if bool(self.body) == bool(self.skill_md):
            raise ValueError("send body or skill_md")
        return self


class SandboxIn(In):
    description: str = Field(default="", max_length=2000)
    mode: Literal["read-only", "workspace-write"] = "workspace-write"
    network: Literal["off", "on"] = "off"
    approval: Literal["never", "on-request", "every-write"] = "never"
    image: str | None = Field(default=None, max_length=300, pattern=r"^[A-Za-z0-9][A-Za-z0-9._/:@-]*$")
    cpus: str | None = Field(default=None, pattern=r"^[0-9]{1,2}(\.[0-9]{1,2})?$", description="0.1 or more")
    memory: str | None = Field(
        default=None, pattern=r"^[1-9][0-9]{0,4}[mg]$", description="256m or more, e.g. 512m, 4g"
    )
    timeout_s: int = Field(default=3600, ge=60, le=14_400)
    max_tool_calls: int = Field(default=200, ge=0, le=2000)
    max_concurrent: int = Field(default=20, ge=1, le=200, description="runs at once per agent")
    effort: Effort = "medium"

    @field_validator("cpus")
    @classmethod
    def _some_cpu(cls, v: str | None) -> str | None:
        if v and float(v) < 0.1:  # 0 would be no limit at all
            raise ValueError("cpus must be 0.1 or more")
        return v

    @field_validator("memory")
    @classmethod
    def _some_memory(cls, v: str | None) -> str | None:
        if v and int(v[:-1]) * (1024 if v[-1] == "g" else 1) < 256:
            raise ValueError("memory must be 256m or more: Codex does not start with less")
        return v


class PluginIn(In):
    """A Codex plugin: a git repository with a marketplace, and the plugin's name in it."""

    marketplace: Url = Field(description="https git URL")
    ref: GitRef | None = Field(default=None, description="branch, tag or commit; name a commit to pin it")
    plugin: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")]
    token: Secret = Field(default=None, description="for a private repository; not sent: kept")


class ServiceAuth(In):
    type: Literal["none", "bearer", "header"] = "none"
    header: str | None = None

    @model_validator(mode="after")
    def _header(self):
        if self.type == "header":
            name = self.header or ""
            if (
                not HEADER.fullmatch(name)
                or name.lower() in RESERVED_HEADERS
                or name.lower().startswith("x-oce-")
            ):
                raise ValueError(
                    "header needs a header name such as X-Api-Key, and none that oce-svc sends itself"
                )
        elif self.header:
            raise ValueError("header is only for type 'header'")
        return self


class ServiceTool(In):
    name: ToolName
    description: str = Field(min_length=1, max_length=2000)
    method: METHODS = "POST"
    path: str = Field(pattern=r"^/[^\s?#]*$", max_length=500, description="may hold {params}")
    params: dict[str, Any] = Field(
        default={"type": "object", "properties": {}}, description="JSON Schema, an object"
    )

    @field_validator("params")
    @classmethod
    def _schema(cls, v: dict) -> dict:
        props, need = v.get("properties", {}), v.get("required", [])
        if v.get("type") != "object" or not isinstance(props, dict):
            raise ValueError('params must be a JSON Schema with "type": "object" and "properties"')
        if not isinstance(need, list) or not set(map(str, need)) <= set(props):
            raise ValueError("params.required must name properties")
        if len(str(v)) > 20_000:
            raise ValueError("params is too large")
        return {"properties": {}, **v}

    @model_validator(mode="after")
    def _path(self):
        if ".." in self.path.split("/"):
            raise ValueError("path must not hold '..'")
        if missing := set(PARAM.findall(self.path)) - set(self.params["properties"]):
            raise ValueError(f"path names params that the schema does not have: {', '.join(sorted(missing))}")
        return self


class ServiceIn(In):
    description: str = Field(default="", max_length=2000)
    base_url: Url
    auth: ServiceAuth = ServiceAuth()
    secret: Secret = Field(default=None, description="the token or header value; not sent: kept")
    timeout_s: float = Field(default=30, ge=1, le=300)
    tools: list[ServiceTool] = Field(min_length=1, max_length=60)

    @model_validator(mode="after")
    def _names(self):
        names = [t.name for t in self.tools]
        if len(set(names)) != len(names):
            raise ValueError("two tools have the same name")
        return self


class RepositoryIn(In):
    url: Url = Field(description="https://github.com/acme/shop(.git)")
    default_branch: GitRef = "main"
    token: Secret = Field(default=None, description="push and pull requests; none: read only, patches")
    pull_requests: bool = True
    api_url: Url | None = Field(default=None, description="GitHub Enterprise: https://ghe.acme.com/api/v3")


# ---- running ----
class AskIn(In):
    message: str = Field(min_length=1, max_length=200_000)
    conversation: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9._:-]+$")
    user: str | None = Field(
        default=None, max_length=200, description="the person behind the call, for authz and audit"
    )
    wait_s: float = Field(default=0, ge=0, le=600)
    metadata: dict[str, Any] = {}


class TaskIn(In):
    key: Key
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    instructions: str = Field(min_length=1, max_length=100_000)
    agent: Key
    kind: Literal["code", "ask"] = "code"
    depends_on: list[Key] = Field(default=[], max_length=200)
    run_if: Literal["all_succeeded", "all_finished"] = "all_succeeded"
    priority: int = Field(default=0, ge=-100, le=100)
    max_attempts: int = Field(default=1, ge=1, le=10)
    review: Literal["none", "person"] = "none"
    sandbox: Key | None = None
    repository: Key | None = None

    @model_validator(mode="after")
    def _code_only(self):
        if self.kind == "ask" and (self.sandbox or self.repository):
            raise ValueError("sandbox and repository are only for kind 'code'")
        return self


class TaskGroupIn(In):
    name: str = Field(min_length=1, max_length=200)
    context: str = Field(default="", max_length=100_000, description="goes to every task, e.g. the issue")
    tasks: list[TaskIn] = Field(min_length=1, max_length=1000)
    max_parallel: int | None = Field(default=None, ge=1, le=200)
    on_failure: Literal["skip_dependents", "stop_all", "continue"] = "skip_dependents"
    user: str | None = Field(default=None, max_length=200)
    metadata: dict[str, Any] = {}


class TasksAdd(In):
    tasks: list[TaskIn] = Field(min_length=1, max_length=1000)


class GroupControl(In):
    action: Literal["pause", "resume", "cancel"]


class RunControl(In):
    action: Literal["stop", "pause", "resume"]
    user: str | None = Field(default=None, max_length=200)


class MessageIn(In):
    text: str = Field(min_length=1, max_length=20_000)
    user: str | None = Field(default=None, max_length=200)


class ApprovalIn(In):
    decision: Literal["accept", "accept_for_run", "decline", "cancel"]
    user: str | None = Field(default=None, max_length=200)


class ReviewIn(In):
    decision: Literal["approve", "rework", "reject"]
    feedback: str = Field(default="", max_length=50_000)
    user: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _feedback(self):
        if self.decision == "rework" and not self.feedback.strip():
            raise ValueError("rework needs feedback: say what to change")
        return self


class RetryIn(In):
    feedback: str = Field(default="", max_length=50_000, description="what to do differently")
    user: str | None = Field(default=None, max_length=200)


class AuthzCheckIn(In):
    agent: Key
    action: Action = "tool.call"
    resource: str | None = Field(default=None, min_length=1, max_length=300,
                                 description="tool.call: the tool, e.g. billing.create_invoice; codex.command: the "
                                 "command; codex.file_change: the folder. Not for the start of a run or "
                                 "task group")  # fmt: skip
    context: dict[str, Any] = {}

    @model_validator(mode="after")
    def _resource(self):
        if (self.resource is None) != (self.action in ("run.start", "task_group.create")):
            raise ValueError("resource belongs to tool.call and codex.*, and they need it; run.start is about the agent, "
                             "task_group.create about the namespace")  # fmt: skip
        return self
