"""What a namespace holds: agents, skills, sandboxes, plugins, services, repositories. Make, read, replace,
delete, names that do not exist, and what is still in use."""

import uuid

import pytest

from .conftest import rows, task
from .test_namespaces import alone, error, overtaken

TOOL = {"name": "create_invoice", "description": "Make an invoice", "path": "/invoices"}


@pytest.fixture(scope="module")
def ns(service) -> str:
    return service.space()


def at(ns: str, path: str) -> str:
    return f"/namespaces/{ns}/{path}"


def keys(service, ns: str, kind: str) -> list[str]:
    return [x["key"] for x in service.call("GET", at(ns, kind))["items"]]


# ---- agents ----
def test_an_agent_is_made_replaced_and_deleted(service, ns):
    other = service.space()
    service.agent(other, "writer", instructions="Of the other team.")
    path, body = at(ns, "agents/writer"), {
        "name": "Writer",
        "instructions": "You write.",
        "model": "gpt-5.6-terra",
        "effort": "low",
    }
    made = service.call("PUT", path, body)
    assert (made["key"], made["prompt_version"], made["profile"], made["effort"]) == (
        "writer",
        1,
        {"role": "You write."},
        "low",
    )
    assert (
        made["oce"]["synced"] is False
        and made["oce"]["state"] == "absent"
        and "not configured" in made["oce"]["reason"]
    )
    assert service.call("PUT", path, body)["prompt_version"] == 1  # nothing new
    listed = next(a for a in service.call("GET", at(ns, "agents"))["items"] if a["key"] == "writer")
    assert "profile" not in listed  # only the agent's own GET has it
    assert {**listed, "profile": made["profile"]} == service.call("GET", path)

    profile = {
        "role": "You edit",
        "goals": ["short"],
        "do": [],
        "dont": ["invent"],
        "output_format": "md",
        "examples": [],
    }
    second = service.call("PUT", path, {"name": "Editor", "profile": profile, "tools": ["web_search", "*"]})
    assert (second["name"], second["prompt_version"], second["profile"]) == ("Editor", 2, profile)
    assert (second["model"], second["effort"], second["tools"]) == (
        None,
        None,
        ["web_search", "*"],
    )  # replaced, not merged
    assert service.call("GET", path)["created_at"] == made["created_at"]
    assert (
        "writer" in keys(service, ns, "agents")
        and service.call("GET", at(other, "agents/writer"))["name"] == "Writer"
    )

    service.call("DELETE", path, want=204)
    assert error(service, "GET", path, want=404)["message"] == "agent 'writer' not found"
    service.call("DELETE", path, want=404)
    assert "writer" not in keys(service, ns, "agents") and "writer" in keys(service, other, "agents")
    assert service.call("PUT", path, {"name": "Back"})["name"] == "Back"


def test_an_agent_names_only_what_exists(service, ns):
    service.billing(ns)
    for body, details in (({"skills": ["task-breakdown", "nope"]}, {"skills": ["nope"]}),
            ({"plugins": ["nope"]}, {"plugins": ["nope"]}),
                          ({"tools": ["billing.*", "billing.refund", "crm.*", "billing"]},
                          {"tools": ["billing.refund", "crm.*", "billing"]})):  # fmt: skip
        got = error(service, "PUT", at(ns, "agents/typo"), {"name": "T", **body})
        assert (got["code"], got["details"]) == ("invalid_request", details) and "unknown" in got["message"]
    for body, text in (({"model": "gpt-9"}, "'gpt-9' is not enabled"),
            ({"effort": "max"}, "'max' is not enabled"),
                       ({"instructions": "a", "profile": {"role": "b"}}, "not both"),
                       ({"nmae": "x"}, "nmae")):  # fmt: skip
        assert text in error(service, "PUT", at(ns, "agents/typo"), {"name": "T", **body})["message"]
    assert error(service, "PUT", at(ns, "agents/Bad_Key"), {"name": "T"})["details"][0]["field"] == "agent"
    service.call("GET", at(ns, "agents/typo"), want=404)
    service.call(
        "PUT",
        at(ns, "agents/good"),
        {"name": "G", "tools": ["billing.create_invoice"], "skills": ["task-breakdown"]},
    )


# ---- skills ----
def test_a_skill_is_versioned_and_leaves_its_agents_when_it_is_deleted(service, ns):
    path = at(ns, "skills/style")
    made = service.call(
        "PUT", path, {"skill_md": "---\nname: Style\ndescription: How we write\n---\nBe brief.\n"}
    )
    assert (made["name"], made["description"], made["body"], made["version"]) == (
        "Style",
        "How we write",
        "Be brief.\n",
        1,
    )
    same = {"name": "Style", "description": "How we write"}
    assert service.call("PUT", path, {"body": "Be brief.\n", **same})["version"] == 1
    assert service.call("PUT", path, {"body": "Be long.\n", **same})["version"] == 2
    service.agent(ns, "styled", skills=["style", "code-review", "style"])
    assert service.call("GET", at(ns, "agents/styled"))["skills"] == ["style", "code-review"]
    service.call("DELETE", path, want=204)
    assert service.call("GET", at(ns, "agents/styled"))["skills"] == ["code-review"]
    service.call("GET", path, want=404)
    for body in ({}, {"body": "a", "skill_md": "b"}, {"skill_md": "---\nname: x\n"}):
        assert error(service, "PUT", path, body)["code"] == "invalid_request"


def test_a_small_skill_cannot_fill_the_memory(service, ns):
    levels = ["a: &l0 x"] + [f"b{i}: &l{i} [{', '.join([f'*l{i - 1}'] * 10)}]" for i in range(1, 13)]
    md = "---\n" + "\n".join(levels) + "\nname: *l12\n---\nx"
    assert "must be a text" in error(service, "PUT", at(ns, "skills/bomb"), {"skill_md": md})["message"]


def test_a_skill_that_cannot_be_stored_is_a_bad_request(service, ns):
    for line in ('name: "a\\0b"', 'description: "a\\x00b"', 'name: "a\\ud800b"', 'other: "\\UFFFFFFFF"'):
        r = alone(service, "PUT", at(ns, "skills/odd"), {"skill_md": f"---\n{line}\n---\nx"})
        assert r.status_code == 422, line
    service.call("GET", at(ns, "skills/odd"), want=404)


def test_shared_skills_can_be_used_and_overridden_but_not_deleted(service, ns):
    listed = {s["key"]: s for s in service.call("GET", at(ns, "skills"))["items"]}
    assert listed["estimation"]["scope"] == "installation" and "body" not in listed["estimation"]
    service.call("DELETE", at(ns, "skills/estimation"), want=404)
    service.call("PUT", at(ns, "skills/estimation"), {"body": "Ours."})
    mine = service.call("GET", at(ns, "skills/estimation"))
    assert (mine["scope"], mine["body"]) == ("namespace", "Ours.") and keys(service, ns, "skills").count(
        "estimation"
    ) == 1
    other = service.space()
    assert service.call("GET", at(other, "skills/estimation"))["scope"] == "installation"
    service.call("DELETE", at(ns, "skills/estimation"), want=204)
    assert service.call("GET", at(ns, "skills/estimation"))["scope"] == "installation"


def stored_elsewhere(service, kind: str, body: dict) -> str:
    """The key under which another namespace's item is stored: its own and an ending of the namespace's id."""
    other = service.space()
    service.call("PUT", at(other, f"{kind}/playbook"), body)
    return f"playbook-{service.call('GET', f'/namespaces/{other}')['id'].replace('-', '')[-12:]}"


def test_another_namespace_is_not_reached_through_its_stored_keys(service, ns):
    for kind, body in (
        ("skills", {"body": "Their secret way."}),
        ("sandboxes", {}),
        ("agents", {"name": "Theirs"}),
    ):
        key = stored_elsewhere(service, kind, body)
        assert key not in keys(service, ns, kind)
        for method in ("GET", "DELETE"):
            service.call(method, at(ns, f"{kind}/{key}"), want=404)


def test_an_agent_cannot_use_another_namespaces_skill(service, ns):
    key = stored_elsewhere(service, "skills", {"body": "Their secret way."})
    assert error(service, "PUT", at(ns, "agents/thief"), {"name": "T", "skills": [key]})["details"] == {
        "skills": [key]
    }


# ---- sandboxes ----
def test_sandboxes(service, ns):
    shared = service.call("GET", at(ns, "sandboxes/code-auto"))
    assert (shared["scope"], shared["network"], shared["mode"]) == ("installation", "off", "workspace-write")
    made = service.call(
        "PUT", at(ns, "sandboxes/big"), {"cpus": "4", "memory": "8g", "network": "on", "timeout_s": 120}
    )
    assert (made["scope"], made["cpus"], made["memory"], made["network"], made["timeout_s"]) == (
        "namespace",
        "4",
        "8g",
        "on",
        120,
    )
    for more in ({"cpus": "4.5"}, {"memory": "9g"}):
        assert "at most" in error(service, "PUT", at(ns, "sandboxes/big"), more)["message"]
    again = service.call("PUT", at(ns, "sandboxes/big"), {"effort": "high", "image": shared["image"]})
    assert (again["cpus"], again["network"], again["effort"]) == (
        shared["cpus"],
        "off",
        "high",
    )  # replaced: the defaults are back
    assert keys(service, ns, "sandboxes") == ["big", "code-auto"]
    assert error(service, "PUT", at(ns, "sandboxes/code-auto"), {}, 409)["code"] == "conflict"
    assert (
        "SANDBOX_IMAGES"
        in error(service, "PUT", at(ns, "sandboxes/evil"), {"image": "evil/box:1"})["message"]
    )
    service.call("DELETE", at(ns, "sandboxes/code-auto"), want=404)
    service.call("DELETE", at(ns, "sandboxes/big"), want=204)
    service.call("GET", at(ns, "sandboxes/big"), want=404)


# ---- services, plugins, repositories ----
def test_a_service_is_checked_replaced_and_kept_while_an_agent_uses_it(service, ns):
    path, base = at(ns, "services/crm"), f"{service.world}/billing"
    bearer = {"base_url": f"{base}/", "auth": {"type": "bearer"}, "tools": [TOOL]}
    assert "needs the field secret" in error(service, "PUT", path, bearer)["message"]
    made = service.call("PUT", path, {**bearer, "secret": "crm-secret-123456"})
    assert (made["base_url"], made["secret_set"], made["secret_hint"], made["tools"][0]["method"]) == (
        base,
        True,
        "…3456",
        "POST",
    )
    kept = service.call("PUT", path, {**bearer, "description": "CRM"})
    assert (kept["description"], kept["secret_hint"], kept["created_at"]) == (
        "CRM",
        "…3456",
        made["created_at"],
    )
    for more, text in (({"base_url": "http://127.0.0.1:1/x"}, "never sent to a new address"),
            ({"base_url": "http://127.0.0.2/x"}, "OCE_EGRESS_ALLOW_HOSTS"),
                       ({"base_url": f"{base}?a=1"}, "?query"), ({"tools": [TOOL, TOOL]}, "same name"),
                       ({"secret": "  ", "base_url": "http://127.0.0.1:1"}, "never sent")):  # fmt: skip
        assert text in error(service, "PUT", path, bearer | more)["message"], more
    assert service.call("GET", path) == kept
    assert error(service, "PUT", at(ns, f"services/{'a' * 25}"), bearer)["details"][0]["field"] == "service"

    service.agent(ns, "seller", tools=["crm.create_invoice"])
    used = error(service, "DELETE", path, want=409)
    assert (used["code"], used["details"]) == ("conflict", {"agents": ["seller"]})
    service.call("DELETE", at(ns, "agents/seller"), want=204)
    service.call("DELETE", path, want=204)
    assert error(service, "GET", path, want=404)["message"] == "service 'crm' not found"


def test_a_plugin_is_kept_while_an_agent_uses_it(service, ns):
    path, body = at(ns, "plugins/lint"), {
        "marketplace": f"{service.world}/acme/plugins.git",
        "plugin": "lint",
        "ref": "v1",
    }
    made = service.call("PUT", path, {**body, "token": "plugin-token-123456"})
    assert (made["ref"], made["secret_set"]) == ("v1", True)
    assert service.call("PUT", path, body)["secret_hint"] == "…3456"
    for more in (
        {"marketplace": "https://127.0.0.2/a/b"},
        {"marketplace": "http://127.0.0.1:1/a/b"},
        {"ref": "-x"},
        {"plugin": "a b"},
    ):
        assert error(service, "PUT", path, body | more)["code"] == "invalid_request", more
    service.agent(ns, "linter", plugins=["lint"])
    assert error(service, "DELETE", path, want=409)["details"] == {"agents": ["linter"]}
    service.agent(ns, "linter")
    service.call("DELETE", path, want=204)
    assert keys(service, ns, "plugins") == []


def test_a_repository_keeps_its_token_at_its_own_address(service, ns):
    path, url = at(ns, "repositories/shop"), f"{service.world}/acme/shop"
    token = {"token": "repo-token-123456"}
    assert "pull requests need api_url" in error(service, "PUT", path, {"url": url, **token})["message"]
    made = service.call(
        "PUT", path, {"url": url, "api_url": f"{service.world}/api/v3/", "default_branch": "dev", **token}
    )
    assert (made["url"], made["repo"], made["api_url"], made["default_branch"]) == (
        f"{url}.git",
        "acme/shop",
        f"{service.world}/api/v3",
        "dev",
    )
    for body in ({"url": "http://127.0.0.1:1/acme/shop"}, {"url": url, "api_url": "http://127.0.0.1:1/api"}):
        assert "never sent to a new" in error(service, "PUT", path, body)["message"]
    assert service.call("PUT", path, {"url": f"{service.world}/acme/other"})["secret_hint"] == "…3456"
    for bad in (f"{service.world}/acme", "https://127.0.0.2/a/b", "git@github.com:acme/shop.git"):
        error(service, "PUT", path, {"url": bad})
    assert keys(service, ns, "repositories") == ["shop"]
    service.call("DELETE", path, want=204)
    service.call("DELETE", path, want=404)


def test_a_token_that_is_stored_meanwhile_does_not_meet_another_calls_address(service):
    """Somebody who may configure the namespace repeats addresses of his own while its owner stores the real token."""
    ns, good, evil = service.space(), service.world, "http://127.0.0.1:1"
    path, his = at(ns, "repositories/shop"), {"token": "his-token-123456"}
    change = """UPDATE oce.resources r SET secret = 'real', spec = r.spec || jsonb_build_object('url', $2::text, 'api_url',
                $3::text) FROM oce.spaces s WHERE s.id = r.space_id AND s.key = $1"""
    for url, api in ((good, evil), (evil, good), (evil, evil)):
        body = {"url": f"{url}/acme/shop", "api_url": f"{api}/api"}
        service.call("PUT", path, body | his)
        r = overtaken(service, change, (ns, f"{good}/acme/shop.git", f"{good}/api"), path, body)
        assert r.status_code == 422 and "never sent to a new address" in r.text, r.text
        (spec, secret), = rows(service, "SELECT r.spec::text, r.secret FROM oce.resources r JOIN oce.spaces s ON "
                               "s.id = r.space_id WHERE s.key = $1", ns)  # fmt: skip
        assert secret == "real" and evil not in spec


def test_what_a_task_group_still_needs_cannot_be_deleted(service):
    ns = service.space()
    service.agent(ns)
    service.call("PUT", at(ns, "sandboxes/small"), {"memory": "1g"})
    service.call("PUT", at(ns, "repositories/shop"), {"url": f"{service.world}/acme/shop"})
    g = service.group(
        ns,
        [
            task("wait", "SLEEP: 60"),
            task("later", "ANSWER: x", depends_on=["wait"], sandbox="small", repository="shop"),
        ],
    )
    for kind, key in (("sandbox", "small"), ("repository", "shop")):
        path = at(ns, {"sandbox": "sandboxes", "repository": "repositories"}[kind] + f"/{key}")
        used = error(service, "DELETE", path, want=409)
        assert used["message"] == f"{kind} '{key}' is used by a task group that is still going" and used[
            "details"
        ] == {"task_group": g["id"]}
    service.call("POST", at(ns, f"task-groups/{g['id']}/control"), {"action": "cancel"})
    assert service.ended(ns, g)["status"] == "canceled"
    service.call("DELETE", at(ns, "sandboxes/small"), want=204)
    service.call("DELETE", at(ns, "repositories/shop"), want=204)


def test_a_host_name_that_cannot_exist_is_a_bad_request(service, ns):
    host, tries = "https://" + "a" * 64 + ".example.com", {}
    for path, body in (("services/crm", {"base_url": host, "tools": [TOOL]}),
            ("plugins/lint", {"marketplace": f"{host}/a/b", "plugin": "x"}),
                       ("repositories/shop", {"url": f"{host}/a/b"}), ("authz", {"url": host}),
                       ("openai", {"api_key": uuid.uuid4().hex, "base_url": host})):  # fmt: skip
        tries[path] = alone(service, "PUT", at(ns, path), body).status_code
    assert set(tries.values()) == {422}, tries
