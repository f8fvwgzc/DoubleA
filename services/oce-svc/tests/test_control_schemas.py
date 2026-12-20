"""What `/v1` accepts as a body (R91, app/control/schemas.py), and the two bodies that are read further: a
SKILL.md and a repository address (app/control/catalog.py). No service is needed."""

import pytest
from app.control import catalog, schemas
from app.control.errors import ApiError, convert
from app.utils.egress import EgressError
from pydantic import SecretStr, ValidationError

TOOL = {"name": "create_invoice", "description": "Make an invoice", "path": "/invoices"}
SERVICE = {"base_url": "https://billing.acme.com", "tools": [TOOL]}
TASK = {"key": "build", "title": "Build", "instructions": "Do it", "agent": "coder"}
BODIES = {  # the smallest good body of each kind
    "ClientIn": {"name": "shop", "scopes": ["read"]},
    "Limits": {},
    "ModelIn": {"id": "gpt-5.6-terra"},
    "OpenAIIn": {},
    "AuthzIn": {"url": "https://authz.acme.com/evaluation"},
    "NamespaceIn": {"key": "team-a"},
    "NamespacePatch": {},
    "Profile": {"role": "You review"},
    "AgentIn": {"name": "Coder"},
    "SkillIn": {"body": "Be brief."},
    "SandboxIn": {},
    "PluginIn": {"marketplace": "https://github.com/acme/plugins", "plugin": "lint"},
    "ServiceAuth": {},
    "ServiceTool": TOOL,
    "ServiceIn": SERVICE,
    "RepositoryIn": {"url": "https://github.com/acme/shop"},
    "AskIn": {"message": "hi"},
    "TaskIn": TASK,
    "TaskGroupIn": {"name": "Work", "tasks": [TASK]},
    "TasksAdd": {"tasks": [TASK]},
    "GroupControl": {"action": "pause"},
    "RunControl": {"action": "stop"},
    "MessageIn": {"text": "go on"},
    "ApprovalIn": {"decision": "accept"},
    "ReviewIn": {"decision": "approve"},
    "RetryIn": {},
    "AuthzCheckIn": {"agent": "coder", "resource": "billing.create_invoice"},
}


def make(model: str, **more):
    return getattr(schemas, model).model_validate(BODIES[model] | more)


def refused(model: str, **more) -> str:
    with pytest.raises(ValidationError) as e:
        make(model, **more)
    return str(e.value)


@pytest.mark.parametrize("model", BODIES)
def test_the_smallest_body_is_enough_and_a_typo_is_refused(model):
    make(model)
    assert "Extra inputs are not permitted" in refused(model, typo=1)


def test_every_body_of_the_module_is_covered_here():
    kinds = {
        n for n, v in vars(schemas).items() if isinstance(v, type) and issubclass(v, schemas.In) and n != "In"
    }
    assert kinds == set(BODIES)


@pytest.mark.parametrize("key", ["ab", "team-a", "a1", "a" * 60])
def test_good_keys(key):
    assert make("NamespaceIn", key=key).key == key


@pytest.mark.parametrize(
    "key", ["", "a", "A1", "1a", "-ab", "ab-", "a_b", "a.b", "a b", "ab\n", "é1", "a" * 61, 12, None]
)
def test_bad_keys(key):
    refused("NamespaceIn", key=key)
    refused("TaskIn", agent=key)


def test_a_service_key_is_short_so_its_tool_names_fit_openai():
    assert schemas.SERVICE_KEY.validate_python("a" * 24)
    with pytest.raises(ValidationError):
        schemas.SERVICE_KEY.validate_python("a" * 25)
    make("ServiceTool", name="a" * 36)
    for bad in ("a" * 37, "Create", "create-invoice", "create__x" * 5, "1x", ""):
        refused("ServiceTool", name=bad)


def test_tool_patterns():
    good = ["*", "web_search", "billing.*", "billing.create_invoice", "team-billing.get"]
    assert make("AgentIn", tools=good).tools == good
    for bad in ("billing.", ".get", "a.b.c", "billing.get*", "Billing.get", "bill ing", "**"):
        refused("AgentIn", tools=[bad])


@pytest.mark.parametrize(
    "ref", ["-upload-pack=x", "a..b", "a//b", "main/", "x.lock", "v1.", "", "a b", "a;b", "$(id)", "a" * 201]
)
def test_a_git_ref_that_could_be_an_option_or_a_path_is_refused(ref):
    refused("PluginIn", ref=ref)
    refused("RepositoryIn", default_branch=ref)


def test_good_git_refs():
    for ref in ("main", "release/1.2", "v1.0.0", "0f" * 20):
        assert make("PluginIn", ref=ref).ref == make("RepositoryIn", default_branch=ref).default_branch == ref


def test_client_scopes_and_names():
    assert make("ClientIn").namespaces is None
    refused("ClientIn", scopes=[])
    refused("ClientIn", scopes=["root"])
    refused("ClientIn", namespaces=["Bad Key"])
    for name in ("", "x", "a/b", "-shop", "a" * 80, "shop\n"):
        refused("ClientIn", name=name)


def test_limits_have_a_lowest_and_a_highest_value():
    for field, most in (("max_tasks_per_group", 1000), ("max_parallel_tasks", 200),
            ("max_active_groups", 1000),
                        ("max_running_runs", 400)):  # fmt: skip
        assert getattr(make("Limits", **{field: most}), field) == most
        for bad in (0, -1, most + 1, "many"):
            refused("Limits", **{field: bad})


def test_openai_settings():
    body = make("OpenAIIn", api_key="sk-not-real-123456", verify=False)
    assert body.verify_key is False and "sk-not-real" not in repr(body)
    assert make("OpenAIIn").verify_key is True
    assert "default_effort must be one of efforts" in refused(
        "ModelIn", efforts=["low"], default_effort="high"
    )
    refused("ModelIn", efforts=["ultra"])
    refused("ModelIn", id="gpt 5")
    refused("OpenAIIn", models=[{"id": f"m{i}"} for i in range(51)])


def test_an_agent_has_one_prompt_and_a_skill_one_text():
    assert "not both" in refused("AgentIn", instructions="x", profile={"role": "y"})
    refused("AgentIn", name="")
    assert "send body or skill_md" in refused("SkillIn", skill_md="---\nname: x\n---\ny")
    with pytest.raises(ValidationError):
        schemas.SkillIn()


def test_sandbox_values():
    s = make("SandboxIn", memory="512m", cpus="0.5", image="ghcr.io/acme/box:1@sha256:ab")
    assert (s.mode, s.network, s.approval, s.timeout_s) == ("workspace-write", "off", "never", 3600)
    for bad in ({"mode": "danger-full-access"}, {"network": "host"}, {"approval": "always"},
            {"memory": "4gb"}, {"memory": "0g"},
                {"cpus": "lots"}, {"cpus": "100"}, {"cpus": "0"}, {"cpus": "0.0"}, {"cpus": "0.09"}, {"memory": "255m"}, {"timeout_s": 59}, {"timeout_s": 14_401},
                {"max_tool_calls": -1},
                {"max_concurrent": 0}, {"image": "--privileged"}, {"image": "a b"},
                {"effort": "ultra"}):  # fmt: skip
        refused("SandboxIn", **bad)


def test_service_auth_takes_a_safe_header_only_for_type_header():
    assert make("ServiceAuth", type="header", header="X-Api-Key").header == "X-Api-Key"
    for bad in (None, "", "Host", "content-length", "Cookie", "X Key", "X-Key\r\nX-Other: 1", "Überkey"):
        refused("ServiceAuth", type="header", header=bad)
    for own in ("X-OCE-Namespace", "x-oce-user", "X-Key\n"):  # what oce-svc says about the caller stays true
        refused("ServiceAuth", type="header", header=own)
    refused("ServiceAuth", type="bearer", header="X-Api-Key")
    refused("ServiceAuth", type="basic")


def test_a_service_tool_path_and_its_params_belong_together():
    props = {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}
    assert make("ServiceTool", path="/invoices/{id}", params=props).method == "POST"
    assert "customer" in refused("ServiceTool", path="/invoices/{customer}", params=props)
    for path in ("invoices", "/a/../admin", "/a?x=1", "/a#x", "/a b", "https://evil.example/x", ""):
        refused("ServiceTool", path=path)
    for params in ({"type": "array"}, {"type": "object", "properties": []}, {**props, "required": ["nope"]},
                   {**props, "required": "id"}, {**props, "description": "x" * 20_001}):  # fmt: skip
        refused("ServiceTool", path="/a", params=params)
    refused("ServiceTool", method="TRACE")
    assert (
        make("ServiceTool", params={"type": "object"}).params["properties"] == {}
    )  # a call without arguments
    assert "id" in refused("ServiceTool", path="/a/{id}", params={"type": "object"})


def test_a_service_has_tools_with_different_names():
    assert "same name" in refused("ServiceIn", tools=[TOOL, TOOL])
    refused("ServiceIn", tools=[])
    refused("ServiceIn", timeout_s=301)
    assert "s3cret" not in repr(make("ServiceIn", secret="s3cret-value")) and make("ServiceIn").secret is None


def test_what_a_task_may_say():
    t = make("TaskIn")
    assert (t.kind, t.run_if, t.max_attempts, t.review) == ("code", "all_succeeded", 1, "none")
    for more in ({"sandbox": "big"}, {"repository": "shop"}):
        make("TaskIn", **more)
        assert "only for kind 'code'" in refused("TaskIn", kind="ask", **more)
    for bad in (
        {"max_attempts": 0},
        {"max_attempts": 11},
        {"priority": 101},
        {"run_if": "any"},
        {"instructions": ""},
    ):
        refused("TaskIn", **bad)
    refused("TaskGroupIn", tasks=[])
    refused("TaskGroupIn", on_failure="ignore")


def test_rework_needs_feedback():
    assert "rework needs feedback" in refused("ReviewIn", decision="rework", feedback="  \n")
    assert make("ReviewIn", decision="rework", feedback="shorter").feedback == "shorter"


def test_ask_waits_at_most_ten_minutes_and_has_a_plain_conversation_name():
    make("AskIn", wait_s=600, conversation="shop:42")
    refused("AskIn", wait_s=601)
    refused("AskIn", conversation="a b")
    refused("AskIn", message="")


def test_labels_have_the_same_limits_when_they_are_changed():
    for labels in ({"k" * 61: "v"}, {"k": "v" * 201}):
        refused("NamespaceIn", labels=labels)
        refused("NamespacePatch", labels=labels)


def test_a_client_cannot_have_the_name_of_our_own_callers():
    for name in ("admin", "Admin", "bootstrap"):
        assert "choose another name" in refused("ClientIn", name=name)


@pytest.mark.parametrize(("model", "field"), [("OpenAIIn", "api_key"), ("AuthzIn", "token"), ("PluginIn", "token"),
                                              ("ServiceIn", "secret"), ("RepositoryIn", "token")])  # fmt: skip
def test_a_secret_is_long_enough_to_be_cut_out_and_a_blank_one_is_not_sent(model, field):
    with pytest.raises(ValidationError) as e:
        make(model, **{field: "pin4711"})
    said = convert(e.value)
    assert "8 characters or more" in said.message and "pin4711" not in f"{said.message} {said.details}"
    assert getattr(make(model, **{field: " secret-1 "}), field).get_secret_value() == "secret-1"
    assert getattr(make(model, **{field: "  "}), field) is None
    for bad in ("abcdefghijk\0lm", "abcdefgh\r\nX-Other: 1", "abcdefghijk\x7f", "abcdefghijk\ud800"):
        with pytest.raises(ValidationError) as e:
            make(model, **{field: bad})
        said = convert(e.value)
        assert said.status == 422 and "abcdefgh" not in f"{said.message} {said.details}"


def test_what_postgres_cannot_store_is_refused_wherever_it_is():
    for bad in ("a\0b", "\ud800"):
        for where in (bad, {"deep": [{"er": bad}]}, {bad: 1}):
            refused("AskIn", metadata={"x": where})
        refused("NamespaceIn", labels={"team": bad})
        refused("TaskGroupIn", tasks=[{**TASK, "instructions": bad}])
    assert make("AskIn", metadata={"x": ["é", "😀", 1, None]}).metadata["x"][1] == "😀"
    for bad in (float("nan"), float("inf"), float("-inf")):
        for model, field in (("AskIn", "metadata"), ("TaskGroupIn", "metadata"), ("AuthzCheckIn", "context")):
            assert "NaN or Infinity" in refused(model, **{field: {"x": [{"y": bad}]}})
        refused("ServiceTool", params={"type": "object", "properties": {"n": {"maximum": bad}}})
    assert make("AskIn", metadata={"x": 1e308}).metadata["x"] == 1e308


def test_a_task_title_is_never_blank():
    assert make("TaskIn", title="  Build it ").title == "Build it"
    refused("TaskIn", title="   ")


def test_a_check_names_a_resource_only_where_there_is_one():
    for action in ("run.start", "task_group.create"):
        assert schemas.AuthzCheckIn(agent="coder", action=action).resource is None
        assert "resource belongs to" in refused("AuthzCheckIn", action=action)
    for action in ("tool.call", "codex.command", "codex.file_change"):
        assert "they need it" in refused("AuthzCheckIn", action=action, resource=None)
    refused("AuthzCheckIn", action="fly")


# ---- a SKILL.md ----
def skill(text: str, **more) -> tuple[str, str, str]:
    return catalog.parse_skill(schemas.SkillIn(skill_md=text, **more))


def test_a_skill_md_brings_its_name_and_description():
    md = "---\nname: Review\ndescription: Find bugs\n---\n\n# Steps\n---\nLook.\n"
    assert skill(md) == ("Review", "Find bugs", "# Steps\n---\nLook.\n")
    assert skill(md.replace("\n", "\r\n")) == skill("\ufeff" + md) == skill(md)
    assert skill(md, name="Mine", description="Better")[:2] == ("Mine", "Better")
    assert skill("Just text") == ("", "", "Just text\n")
    assert skill("---\nname: 2024\nmade: 2024-13-45\n---\nx")[:2] == ("2024", "")


def nested(link: str) -> str:
    """Twelve levels, each with ten times the one before it: 10^12 items when they are written out."""
    levels = ["l0: &l0 {a: b}"] + [link.format(i, ", ".join([f"*l{i - 1}"] * 10)) for i in range(1, 13)]
    return "---\n" + "\n".join(levels) + "\nname: *l12\n---\nx"


@pytest.mark.parametrize("link", ["l{0}: &l{0} [{1}]", "l{0}: &l{0} {{<<: [{1}]}}"])
def test_a_small_skill_md_cannot_grow(link):
    with pytest.raises(ApiError, match="name in the front matter must be a text"):
        skill(nested(link))


@pytest.mark.parametrize(("text", "why"), [
    ("---\nname: x\nno end", "no closing ---"), ("---\na: [\n---\nx", "not valid YAML"),
    ("---\n- a\n---\nx", "list of fields"), ("---\na: " + "[" * 5000 + "\n---\nx", "not valid YAML"),
    ("---\nname: x\n---\n \n", "no text"), ("   ", "no text"),
    ('---\nname: "a\\0b"\n---\nx', "name in the front matter: must not hold a NUL"),
    ('---\ndescription: "a\\x00b"\n---\nx', "description in the front matter: must not hold a NUL"),
    ('---\nname: "a\\ud800b"\n---\nx', "name in the front matter: .*surrogates"),
    ('---\nother: "\\UFFFFFFFF"\n---\nx', "not valid YAML")])  # fmt: skip
def test_a_broken_skill_md_says_what_is_wrong(text, why):
    with pytest.raises(ApiError, match=why) as e:
        skill(text)
    assert (e.value.status, e.value.code) == (422, "invalid_request")


# ---- a repository address ----
def spec(url: str, **more) -> dict:
    return catalog.repo_spec(schemas.RepositoryIn(url=url, **more))


def test_a_repository_address_is_normalized():
    want = {"url": "https://github.com/acme/shop.git", "host": "github.com", "repo": "acme/shop",
            "api_url": "https://api.github.com", "default_branch": "main", "pull_requests": True}  # fmt: skip
    for url in (
        "https://github.com/acme/shop",
        "https://github.com/acme/shop.git",
        "https://GitHub.com/acme/shop/",
    ):
        assert spec(url) == want
    own = spec(
        "https://ghe.acme.com:8443/a/b/c",
        api_url="https://ghe.acme.com/api/v3/",
        token=SecretStr("repo-token-1"),
    )
    assert (own["host"], own["repo"], own["api_url"]) == (
        "ghe.acme.com:8443",
        "a/b/c",
        "https://ghe.acme.com/api/v3",
    )


def test_a_repository_address_that_is_not_one_is_refused():
    for url in (
        "https://github.com/acme",
        "https://github.com/acme/shop?x=1",
        "https://github.com/../shop",
        "https://github.com/a//b",
    ):
        with pytest.raises(ApiError, match="owner/name"):
            spec(url)
    for url in (
        "ssh://git@github.com/acme/shop",
        "file:///etc/passwd",
        "http://github.com/acme/shop",
        "https://u:p@github.com/a/b",
    ):
        with pytest.raises(EgressError):
            spec(url)


def test_pull_requests_on_another_host_need_its_api():
    with pytest.raises(ApiError, match="pull requests need api_url"):
        spec("https://git.acme.com/a/b", token="repo-token-1")
    assert spec("https://git.acme.com/a/b", token="repo-token-1", pull_requests=False)["api_url"] is None
    assert spec("https://git.acme.com/a/b")["api_url"] is None  # read only
