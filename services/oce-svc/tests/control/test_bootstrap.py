"""The bootstrap file (OCE_BOOTSTRAP_FILE) and the switches that turn /v1 off. Each test starts the service
again with other settings and puts it back."""

import contextlib
import copy
import uuid

import httpx
import pytest
import yaml
from cryptography.fernet import Fernet

from .conftest import OPENAI_KEY, task
from .test_clients import ask, code, fill, routes
from .test_namespaces import error

SECRETS = {"BOOT_OPENAI_KEY": OPENAI_KEY, "CRM_TOKEN": "crm-token-1234567890"}


def shop_key() -> str:
    return f"shop-key-{uuid.uuid4().hex}"


def again(service, **env: str) -> None:
    service.stop()
    service.start(**env)


@contextlib.contextmanager
def started(service, **env: str):
    try:
        again(service, **env)
        yield
    finally:
        again(service)


class Boot:
    """A bootstrap file, and the service that reads it."""

    def __init__(self, service, path):
        self.service, self.path, self.shop_key = service, path, shop_key()

    def write(self, doc) -> None:
        self.path.write_text(doc if isinstance(doc, str) else yaml.safe_dump(doc, sort_keys=False))

    def env(self, **more: str) -> dict:
        return {"OCE_BOOTSTRAP_FILE": str(self.path), "SHOP_API_KEY": self.shop_key, **SECRETS, **more}

    def state(self) -> dict:
        """Once the pass at the start has ended."""
        return self.service.until(
            lambda: self.service.call("GET", "/bootstrap"), lambda b: b["state"] in ("ready", "failed")
        )

    def applied(self) -> dict[str, str]:
        return {a["item"]: a["at"] for a in self.state()["applied"]}

    def apply(self, doc) -> dict:
        """Write the file and apply it through the API."""
        self.write(doc)
        return self.service.call("POST", "/bootstrap")


@pytest.fixture
def boot(service, tmp_path):
    return Boot(service, tmp_path / "bootstrap.yaml")


def document(service, key: str) -> dict:
    w = service.world
    return {"version": 1, "clients": [{"name": f"shop-{key}", "key": "${SHOP_API_KEY}",
        "scopes": ["read", "run"], "namespaces": [key]}],
            "namespaces": [{
                "key": key, "name": "Boot team", "labels": {"team": "boot"},
                "limits": {"max_tasks_per_group": 5},
                # the order here is not the order in which it must be applied
                "agents": [{"key": "coder", "name": "Coder", "instructions": "You work.",
                "skills": ["style"], "plugins": ["lint"], "tools": ["crm.*"]},
                           {"key": "seller", "name": "Seller", "tools": ["crm.*"]}],
                "openai": {"api_key": "${BOOT_OPENAI_KEY}", "base_url": f"{w}/v1",
                "models": [{"id": "gpt-5.5", "efforts": ["low"]}], "default_model": "gpt-5.5"},
                "authz": {"url": f"{w}/authz/evaluation", "token": "boot-${CRM_TOKEN}"},
                "repositories": [{"key": "shop", "url": f"{w}/acme/shop"}],
                "services": [{"key": "crm", "base_url": f"{w}/billing", "auth": {"type": "bearer"},
                "secret": "${CRM_TOKEN}",
                              "tools": [{"name": "find", "description": "Find", "method": "GET",
                              "path": "/find"}]}],
                "plugins": [{"key": "lint", "marketplace": f"{w}/acme/plugins", "plugin": "lint"}],
                "skills": [{"key": "style", "body": "Be brief."}],
                "sandboxes": [{"key": "small", "memory": "1g"}]}]}  # fmt: skip


def test_the_file_is_applied_at_start_and_again_only_where_it_changed(service, boot):
    key, client = "boot-full", "clients/shop-boot-full"
    ns, doc, new_key = f"namespaces/{key}", document(service, key), shop_key()
    boot.write(doc)
    with started(service, **boot.env()):
        first = boot.state()
        assert (first["state"], first["errors"], first["file"]) == ("ready", {}, str(boot.path))
        parts = (
            "openai",
            "authz",
            "repositories/shop",
            "services/crm",
            "plugins/lint",
            "skills/style",
            "sandboxes/small",
            "agents/coder",
            "agents/seller",
        )
        assert {a["item"] for a in first["applied"]} == {client, ns, *(f"{ns}/{p}" for p in parts)}
        assert service.call("GET", "/status")["bootstrap"] == {"state": "ready", "errors": 0}
        space = service.call("GET", f"/{ns}")
        assert (space["name"], space["labels"], space["limits"]["max_tasks_per_group"]) == (
            "Boot team",
            {"team": "boot"},
            5,
        )
        assert (space["openai"]["key_hint"], space["openai"]["default_model"]) == (
            "…0000",
            "gpt-5.5",
        ) and space["authz"]["token_set"]
        for text in (
            str(first),
            str(space),
            str(service.call("GET", "/audit")),
            (service.tmp / "svc.log").read_text(),
        ):
            assert not [
                name for name, value in boot.env().items() if name != "OCE_BOOTSTRAP_FILE" and value in text
            ]

        # the client's key from the environment works, for its namespace only, and so do all parts together
        service.call("GET", f"/namespaces/{service.space()}", key=boot.shop_key, want=404)
        body = {"name": "W", "tasks": [task("one", "TOOL: crm__find {}") | {"agent": "seller"}]}
        g = service.call("POST", f"/{ns}/task-groups", body, 201, key=boot.shop_key)
        done = service.ended(key, g)
        assert done["status"] == "succeeded" and '"path": "find"' in done["tasks"][0]["output"], done[
            "tasks"
        ][0]["error"]
        assert service.seen("billing")[-1]["headers"]["authorization"] == "Bearer crm-token-1234567890"
        assert service.seen("authz")[-1]["headers"]["authorization"] == "Bearer boot-crm-token-1234567890"

        # a restart applies nothing again: what people changed since then stays
        before = boot.applied()
        service.call("PUT", f"/{ns}/agents/coder", {"name": "Changed by hand"})
        service.call("DELETE", f"/{ns}/sandboxes/small", want=204)
        again(service, **boot.env())
        assert boot.applied() == before
        assert service.call("GET", f"/{ns}/agents/coder")["name"] == "Changed by hand"
        service.call("GET", f"/{ns}/sandboxes/small", want=404)

        # a changed item, and a changed variable: these two and no other
        changed = copy.deepcopy(doc)
        changed["namespaces"][0]["skills"][0]["body"] = "Be very brief."
        boot.write(changed)
        again(service, **boot.env(SHOP_API_KEY=new_key))
        after = boot.applied()
        assert {i for i in after if after[i] != before[i]} == {client, f"{ns}/skills/style"}
        assert service.call("GET", f"/{ns}/skills/style")["body"] == "Be very brief."
        service.call("GET", f"/{ns}", key=boot.shop_key, want=401)
        service.call("GET", f"/{ns}", key=new_key)
        assert service.call("GET", f"/{ns}/agents/coder")["name"] == "Changed by hand"

        # asked for through the API: every item
        assert service.call("POST", "/bootstrap")["state"] == "ready"
        assert service.call("GET", f"/{ns}/agents/coder")["name"] == "Coder"
        assert service.call("GET", f"/{ns}/sandboxes/small")["memory"] == "1g"

        # a namespace that was deleted comes back whole, and what left the file stays
        service.call("DELETE", f"/{ns}", params={"force": True}, want=204)
        del changed["clients"]
        boot.write(changed)
        again(service, **boot.env())
        assert boot.state()["state"] == "ready"
        assert service.call("GET", f"/{ns}/agents/coder")["skills"] == ["style"]
        service.call("GET", f"/{ns}", key=new_key)


def test_what_fails_is_reported_and_tried_again_and_the_rest_goes_on(service, boot):
    bad = {"version": 1, "clients": [
        {"name": "boot-no-key", "scopes": ["read"]},
        {"name": "boot-short", "key": "too-short", "scopes": ["read"]},
        {"name": "boot-good", "key": "${SHOP_API_KEY}", "scopes": ["read"]},
        {"name": "boot-same", "key": "${SHOP_API_KEY}", "scopes": ["read"]}],
        "namespaces": [
            {"key": "boot-some", "openai": {"api_key": "${NOT_SET_HERE}"},
            "skills": [{"key": "good", "body": "x"}, {"key": "empty"}],
             "agents": [{"key": "coder", "name": "C"}], "services": {"key": "not-a-list"},
             "sandboxes": [{"key": "Bad_Key"}, {"key": "typo", "memroy": "1g"}]},
            {"key": "boot-refused", "openai": {"api_key": "sk-refused-" + "9" * 24,
            "base_url": f"{service.world}/v1"}},
            {"key": "boot-typo", "agnets": []}, {"key": "boot-after", "name": "After"}]}  # fmt: skip
    boot.write(bad)
    with started(service, **boot.env()):
        got = boot.state()
        assert got["state"] == "failed" and service.call("GET", "/status")["bootstrap"] == {
            "state": "failed",
            "errors": len(got["errors"]),
        }
        some = "namespaces/boot-some"
        why = {"clients/boot-no-key": "shorter than 32", "clients/boot-short": "shorter than 32",
        "clients/boot-same": "already has this key",
               f"{some}/openai": "the environment variable NOT_SET_HERE is not set",
               f"{some}/services": "must be a list",
               f"{some}/skills/empty": "send body or skill_md",
               f"{some}/agents/coder": "OpenAI is not configured",
               f"{some}/sandboxes/Bad_Key": "pattern", f"{some}/sandboxes/typo": "memroy",
               "namespaces/boot-refused/openai": "refused this key",
               "namespaces/boot-typo": "unknown fields: agnets"}  # fmt: skip
        assert set(got["errors"]) == set(why) and not [
            i for i, text in why.items() if text not in got["errors"][i]
        ], got["errors"]
        assert "sk-refused" not in str(got) and boot.shop_key not in str(got) and "too-short" not in str(got)
        assert {a["item"] for a in got["applied"]} >= {
            "clients/boot-good",
            some,
            f"{some}/skills/good",
            "namespaces/boot-after",
        }
        service.call("GET", "/namespaces/boot-typo", want=404)
        assert [
            n["key"]
            for n in service.call("GET", "/namespaces", key=boot.shop_key)["items"]
            if n["key"] == "boot-after"
        ]

        # the file is corrected: no restart and no call is needed
        boot.write({"version": 1, "namespaces": [{"key": "boot-some",
        "skills": [{"key": "empty", "body": "now"}], "agents": [
            {"key": "coder", "name": "C"},
],
"openai": {"api_key": "${BOOT_OPENAI_KEY}", "base_url": f"{service.world}/v1"}}]})  # fmt: skip
        done = service.until(lambda: service.call("GET", "/bootstrap"), lambda b: b["state"] == "ready")
        assert done["errors"] == {} and service.call("GET", f"/{some}/skills/empty")["body"] == "now"
        assert service.call("GET", f"/{some}/agents/coder")["name"] == "C"


def test_a_namespace_that_was_made_again_gets_everything_from_the_file(service, boot):
    """Also its channels and schedules, and also when somebody made it again through the API."""
    key, w = "boot-again", service.world
    doc = {"version": 1, "namespaces": [{"key": key, "name": "Again",
        "openai": {"api_key": "${BOOT_OPENAI_KEY}", "base_url": f"{w}/v1"},
        "schedules": [{"key": "daily", "agent": "helper", "message": "Look", "cron": "0 9 * * *", "channels": ["own"]}],
        "agents": [{"key": "helper", "name": "Helper", "tools": ["notify"]}],
        "channels": [{"key": "own", "kind": "webhook", "url": f"{w}/hook", "secret": "${CRM_TOKEN}"}]}]}  # fmt: skip
    ns = f"/namespaces/{key}"
    boot.write(doc)
    with started(service, **boot.env()):
        for again_ in (False, True):
            if again_:
                service.call("DELETE", ns, want=204)
                service.call("POST", "/namespaces", {"key": key, "name": "Again"}, 201)
                again(service, **boot.env())
            assert boot.state()["errors"] == {}
            s = service.call("GET", f"{ns}/schedules/daily")
            assert s["next_at"] and s["channels"] == ["own"]
            assert service.call("GET", f"{ns}/channels/own")["secret_set"]


def test_a_file_that_cannot_be_read_does_not_stop_the_service(service, boot):
    with started(service, **boot.env()):
        got = boot.state()  # there is no file yet
        assert got["state"] == "failed" and "cannot read" in got["errors"]["file"]
        for text, why in (("version: 2\n", "must start with version: 1"),
                ("- a\n", "must start with version: 1"), ("", "version: 1"),
                          ("version: 1\na: [", "not valid YAML"),
                          ("version: 1\nspaces: []\n", "unknown fields: spaces")):  # fmt: skip
            assert why in boot.apply(text)["errors"]["file"], text
        assert boot.apply("version: 1\nclients:\nnamespaces: nothing\n")["errors"] == {
            "namespaces": "must be a list of items that each have 'key'"
        }
        assert boot.apply("version: 1\nclients: []\n")["state"] == "ready"


def test_a_new_secrets_key_applies_the_file_again_so_its_secrets_open(service, boot):
    boot.write(document(service, "boot-rekey"))
    ns, path = "namespaces/boot-rekey", "/namespaces/boot-rekey/agents"
    with started(service, **boot.env()):
        before = boot.applied()
        again(
            service, OCE_SECRETS_KEY=Fernet.generate_key().decode()
        )  # without the file: nobody brings the key again
        service.call("PUT", f"{path}/new", {"name": "N"}, want=503)
        other = {"OCE_SECRETS_KEY": Fernet.generate_key().decode()}
        again(service, **boot.env(**other))
        after = boot.applied()
        assert all(after[i] != before[i] for i in before if i.startswith(ns))
        service.call("PUT", f"{path}/new", {"name": "N"})


# ---- the switches ----
@pytest.fixture
def refuses_all(service):
    """Every route that the API documents, read while it is on, must give this answer to each key."""
    every = [*routes(service), ("GET", "/openapi.json"), ("GET", "/docs"), ("GET", "/nothing")]

    def check(status: int, why: str, *keys: str) -> None:
        for method, path in every:
            for key in keys:
                assert code(ask(service, method, fill(path, "any"), key)) == (status, why), (method, path)

    return check


def test_non_agentic_refuses_everything_on_v1(service, boot, refuses_all):
    boot.write({"version": 1, "namespaces": [{"key": "boot-never"}]})
    with started(service, **boot.env(NON_AGENTIC="TRUE")):
        refuses_all(403, "agentic_disabled", service.env["OCE_ADMIN_KEY"], "")
        assert httpx.get(f"{service.base}/healthz").json() == {"ok": True, "non_agentic": True}
        work = httpx.get(
            f"{service.base}/v1/runs/00000000-0000-4000-8000-000000000000/events"
        )  # work-svc's route
        assert work.status_code == 403
    service.call("GET", "/namespaces/boot-never", want=404)


def test_without_a_good_admin_key_v1_is_off_for_everybody(service, refuses_all):
    made = service.call("POST", "/clients", {"name": "off-client", "scopes": ["admin"]}, 201)
    for key in ("", "x" * 31):
        with started(service, OCE_ADMIN_KEY=key):
            refuses_all(503, "control_api_off", made["key"], key)
            assert httpx.get(f"{service.base}/readyz").status_code == 200
    service.call("GET", "/clients", key=made["key"])


def test_without_a_secrets_key_no_secret_is_stored(service):
    ns = service.space()
    for value, why in (("", "is not set"), ("not-a-fernet-key", "is not a Fernet key")):
        with started(service, OCE_SECRETS_KEY=value):
            assert service.call("GET", "/status")["secrets_configured"] is bool(value)
            got = error(
                service,
                "PUT",
                f"/namespaces/{ns}/openai",
                {"api_key": "sk-new-" + "3" * 30, "verify": False},
                503,
            )
            assert got["code"] == "secrets_unavailable" and why in got["message"]
            service.call("PUT", f"/namespaces/{ns}/skills/style", {"body": "No secret in it."})
    assert service.call("GET", f"/namespaces/{ns}")["openai"]["key_hint"] == "…0000"


def test_the_file_can_move_to_an_authz_svc_without_a_token(service, boot):
    key, at = "boot-authz", {"url": f"{service.world}/authz/evaluation", "token": "${CRM_TOKEN}"}
    doc = {"version": 1, "namespaces": [{"key": key, "authz": at}]}
    with started(service, **boot.env()):
        for authz, token_set in (
            (at, True),
            ({"url": at["url"], "timeout_s": 3}, True),
            ({"url": "http://127.0.0.1:1/x"}, False),
        ):
            doc["namespaces"][0]["authz"] = authz
            assert boot.apply(doc)["errors"] == {}
            now = service.call("GET", f"/namespaces/{key}")["authz"]
            assert (now["url"], now["token_set"]) == (authz["url"], token_set)
