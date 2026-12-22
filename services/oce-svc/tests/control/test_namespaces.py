"""Namespaces: make, change, delete; the OpenAI key and the authz-svc they keep; limits; the audit list."""

import asyncio
import json
import uuid
from concurrent.futures import ThreadPoolExecutor

import asyncpg
import httpx

from .conftest import ADMIN, OPENAI_KEY, rows, task

MODELS = [{"id": "gpt-5.6-terra", "efforts": ["low"]}, {"id": "gpt-5.5"}]


def new() -> str:
    return f"ns-{uuid.uuid4().hex[:8]}"


def alone(service, method: str, path: str, body=None) -> httpx.Response:
    """On its own connection: the service closes it after a 500."""
    return httpx.request(  # json.dumps and not httpx's own: it also writes what a service must refuse
        method, f"{service.base}/v1{path}", content=None if body is None else json.dumps(body),
        headers={"x-api-key": ADMIN, "content-type": "application/json"}, timeout=60)  # fmt: skip


def error(service, method: str, path: str, body=None, want: int = 422) -> dict:
    return service.call(method, path, body, want)["error"]


def overtaken(service, change: str, args: tuple, path: str, body: dict) -> httpx.Response:
    """PUT `body` while another call's change of the same row is not committed yet: the PUT has read the old row when
    it comes to the lock, and writes after the other one."""

    async def go() -> httpx.Response:
        db = await asyncpg.connect(service.env["OCE_DATABASE_URL"].replace("+asyncpg", ""))
        try:
            async with db.transaction():
                assert await db.execute(change, *args) == "UPDATE 1"
                put = asyncio.create_task(asyncio.to_thread(alone, service, "PUT", path, body))
                waits = "SELECT count(*) FROM pg_locks WHERE NOT granted AND transactionid = pg_current_xact_id()::xid"
                async with asyncio.timeout(20):
                    while not await db.fetchval(waits):
                        assert not put.done(), put.result().text
                        await asyncio.sleep(0.02)
            return await put
        finally:
            await db.close()

    return asyncio.run(go())


# ---- make, read, change ----
def test_a_namespace_is_made_found_and_changed(service):
    key, tag = new(), uuid.uuid4().hex
    made = service.call("POST", "/namespaces", {"key": key, "labels": {"team": "a", "tag": tag}}, 201)
    assert (made["key"], made["name"], made["status"]) == (key, key, "active")
    assert made["limits"] == {
        "max_tasks_per_group": 20,
        "max_parallel_tasks": 4,
        "max_active_groups": 20,
        "max_running_runs": 8,
    }
    assert (made["openai"]["configured"], made["openai"]["key_source"]) == (False, "installation")
    assert made["authz"] == {"url": None, "source": "none", "token_set": False}
    assert (
        made == service.call("GET", f"/namespaces/{key}") == service.call("GET", f"/namespaces/{made['id']}")
    )
    assert error(service, "POST", "/namespaces", {"key": key}, 409)["code"] == "conflict"

    def labeled(*labels: str) -> list[str]:
        return [n["key"] for n in service.call("GET", "/namespaces", params={"label": labels})["items"]]

    assert labeled(f"tag={tag}") == labeled(f"tag={tag}", "team=a") == [key]
    assert labeled(f"tag={tag}", "team=b") == labeled(f"nothing={tag}") == []
    assert error(service, "GET", "/namespaces?label=team")["message"] == "label must be key=value"

    changed = service.call("PATCH", f"/namespaces/{key}", {"name": "Team A", "labels": {"team": "b"}})
    assert (changed["name"], changed["labels"], changed["id"]) == ("Team A", {"team": "b"}, made["id"])
    same = service.call("PATCH", f"/namespaces/{key}", {"name": None})
    assert (same["name"], same["labels"]) == ("Team A", {"team": "b"})


def test_a_bad_namespace_names_the_field(service):
    for body, field in (({"key": "Team_A"}, "key"), ({}, "key"), ({"key": "ab", "label": {}}, "label"),
            ({"key": "ab", "labels": {"a": 1}}, "labels.a"),
                        ({"key": "ab", "limits": {"max_parallel_tasks": 0}}, "limits.max_parallel_tasks"),
                        ({"key": "ab", "openai": {"api_key": [OPENAI_KEY]}}, "openai.api_key")):  # fmt: skip
        got = error(service, "POST", "/namespaces", body)
        assert (
            got["code"] == "invalid_request"
            and got["details"][0]["field"] == field
            and OPENAI_KEY not in str(got)
        )
    for method, path in (("GET", ""), ("PATCH", ""), ("DELETE", ""), ("GET", "/agents"), ("PUT", "/openai")):
        assert (
            error(service, method, f"/namespaces/unknown{path}", {}, 404)["message"]
            == "namespace 'unknown' not found"
        )


def test_limits_are_replaced_as_a_whole_and_hold(service):
    ns = service.space(limits={"max_tasks_per_group": 2, "max_active_groups": 1})
    service.agent(ns)

    def limits(**values) -> dict:
        return service.call("PATCH", f"/namespaces/{ns}", {"limits": values})["limits"]

    three = {"name": "W", "tasks": [task(k, "ANSWER: x") for k in ("aa", "bb", "cc")]}
    got = error(service, "POST", f"/namespaces/{ns}/task-groups", three)
    assert (got["code"], got["details"]) == ("too_many_tasks", {"limit": 2, "tasks": 3})
    assert limits(max_parallel_tasks=50) == {
        "max_tasks_per_group": 20,
        "max_parallel_tasks": 50,
        "max_active_groups": 20,
        "max_running_runs": 54,
    }
    assert limits(max_running_runs=1)["max_running_runs"] == 1
    assert limits() == {
        "max_tasks_per_group": 20,
        "max_parallel_tasks": 4,
        "max_active_groups": 20,
        "max_running_runs": 8,
    }
    assert service.call("PATCH", f"/namespaces/{ns}", {"name": "x"})["limits"]["max_tasks_per_group"] == 20


# ---- OpenAI ----
def test_the_openai_key_is_checked_before_anything_is_stored(service):
    ns, v1 = service.space(), f"{service.world}/v1"
    before = service.call("GET", f"/namespaces/{ns}")["openai"]
    good = {"api_key": OPENAI_KEY, "base_url": v1, "models": MODELS}
    cases = [
        ({"api_key": "sk-wrong-" + "1" * 30}, 422, "openai_key_refused", "refused this key"),
        ({"base_url": f"{service.world}/billing"}, 502, "openai_unavailable", "did not answer like OpenAI"),
        ({"base_url": f"{service.world}/nothing"}, 502, "openai_unavailable", "send verify=false"),
        ({"base_url": "http://127.0.0.1:1/v1"}, 422, "invalid_request", "not reachable"),
        ({"base_url": "http://127.0.0.2/v1"}, 422, "invalid_request", "OCE_EGRESS_ALLOW_HOSTS"),
        ({"base_url": "https://127.0.0.2/v1"}, 422, "invalid_request", "not a public address"),
        ({"models": [{"id": "gpt-9"}, {"id": "gpt-5.5"}]}, 422, "invalid_request", "cannot use: gpt-9"),
        ({"models": [{"id": "gpt-5.5"}, {"id": "gpt-5.5"}]}, 422, "invalid_request", "there twice"),
        ({"default_model": "gpt-9"}, 422, "invalid_request", "not one of the enabled models"),
    ]  # fmt: skip
    for more, status, code, text in cases:
        got = error(service, "PUT", f"/namespaces/{ns}/openai", good | more, status)
        assert got["code"] == code and text in got["message"] and "sk-" not in str(got), more
        key = new()  # the same checks when a namespace is made, and then there is none
        assert (
            error(service, "POST", "/namespaces", {"key": key, "openai": good | more}, status)["code"] == code
        )
        service.call("GET", f"/namespaces/{key}", want=404)
    assert service.call("GET", f"/namespaces/{ns}")["openai"] == before

    after = service.call("PUT", f"/namespaces/{ns}/openai", good | {"default_model": "gpt-5.5"})
    assert (after["default_model"], after["key_source"], after["key_hint"]) == (
        "gpt-5.5",
        "namespace",
        "…0000",
    )
    unchecked = {"api_key": "sk-later-" + "2" * 26 + "wxyz", "verify": False}
    assert service.call("PUT", f"/namespaces/{ns}/openai", unchecked)["key_hint"] == "…wxyz"


def test_a_key_without_an_address_is_for_the_installations(service):
    """A company's gateway in OPENAI_BASE_URL. The address is stored with the key: a later one never moves it."""
    ns, gateway = service.space(), f"{service.world}/v1"
    service.stop()
    service.start(OPENAI_BASE_URL=f"{gateway}/")
    try:
        made = service.call(
            "POST", "/namespaces", {"key": new(), "openai": {"api_key": OPENAI_KEY, "models": MODELS}}, 201
        )
        assert made["openai"]["base_url"] == gateway
        own = {"api_key": OPENAI_KEY, "base_url": "https://api.openai.com/v1", "verify": False}
        assert service.call("PUT", f"/namespaces/{ns}/openai", own)["base_url"] == own["base_url"]
    finally:
        service.stop()
        service.start()
    assert service.call("GET", f"/namespaces/{made['key']}")["openai"]["base_url"] == gateway


def test_a_stored_openai_key_never_goes_to_another_address(service):
    ns, other = service.space(), f"{service.world}/billing"
    for url in (other, None, "https://api.openai.com/v1"):
        assert (
            "send api_key together"
            in error(service, "PUT", f"/namespaces/{ns}/openai", {"base_url": url})["message"]
        )
    got = service.call(
        "PUT", f"/namespaces/{ns}/openai", {"models": MODELS, "base_url": f"{service.world}/v1/"}
    )  # the same one
    assert got["base_url"] == f"{service.world}/v1" and got["key_hint"] == "…0000" and len(got["models"]) == 2
    moved = service.call(
        "PUT", f"/namespaces/{ns}/openai", {"api_key": OPENAI_KEY, "base_url": other, "verify": False}
    )
    assert moved["base_url"] == other

    service.call("DELETE", f"/namespaces/{ns}/openai", want=204)
    gone = service.call("GET", f"/namespaces/{ns}")["openai"]
    assert (gone["configured"], gone["key_source"], gone["key_hint"], gone["base_url"]) == (
        False,
        "installation",
        None,
        "https://api.openai.com/v1",
    )
    assert (
        "needs an own api_key"
        in error(service, "PUT", f"/namespaces/{ns}/openai", {"base_url": other})["message"]
    )
    assert (
        error(service, "PUT", f"/namespaces/{ns}/agents/coder", {"name": "C"}, 409)["code"]
        == "openai_not_configured"
    )


def test_a_blank_openai_key_does_not_move_the_stored_one(service):
    ns = service.space()
    r = alone(
        service, "PUT", f"/namespaces/{ns}/openai", {"api_key": "  ", "base_url": f"{service.world}/billing"}
    )
    assert r.status_code == 422
    assert service.call("GET", f"/namespaces/{ns}")["openai"]["base_url"] == f"{service.world}/v1"


def test_a_key_that_is_stored_meanwhile_does_not_meet_another_calls_address(service):
    """Somebody who may configure the namespace repeats an address of his own while its owner stores the real key."""
    ns, evil = service.space(), f"{service.world}/billing"
    path, where = f"/namespaces/{ns}/openai", "FROM oce.spaces WHERE key = $1"
    real = rows(service, f"SELECT openai_secret {where}", ns)[0][0]
    stored = "UPDATE oce.spaces SET openai = $2, openai_secret = $3 WHERE key = $1"
    for body, status, code in (
        ({"base_url": evil}, 422, "invalid_request"),  # the stored key was his own when he sent this
        ({"api_key": "sk-other-" + "1" * 30, "verify": False}, 409, "conflict"),  # checked for `evil`
        ({"models": [{"id": "expensive"}]}, 200, None),
    ):
        service.call("PUT", path, {"api_key": "sk-his-" + "2" * 30, "base_url": evil, "verify": False})
        r = overtaken(service, stored, (ns, "{}", real), path, body)
        assert r.status_code == status and (code is None or r.json()["error"]["code"] == code), r.text
        conf, secret = rows(service, f"SELECT openai::text, openai_secret {where}", ns)[0]
        assert secret == real and "base_url" not in conf, body


def test_an_authz_token_does_not_meet_another_calls_address(service):
    ns, good, evil = service.space(), "http://127.0.0.1:1/good", "http://127.0.0.1:2/evil"
    service.call("PUT", f"/namespaces/{ns}/authz", {"url": evil, "token": "his-token-123456"})
    change = "UPDATE oce.spaces SET authz = jsonb_set(authz, '{url}', to_jsonb($2::text)), authz_secret = 'real' WHERE key = $1"
    r = overtaken(service, change, (ns, good), f"/namespaces/{ns}/authz", {"url": evil})
    assert r.status_code == 422 and "send the token again" in r.json()["error"]["message"]
    assert rows(service, "SELECT authz->>'url', authz_secret FROM oce.spaces WHERE key = $1", ns) == [
        (good, "real")
    ]


def test_the_shown_default_model_is_one_of_the_enabled_ones(service):
    ns, body = service.space(), {
        "api_key": OPENAI_KEY,
        "base_url": f"{service.world}/v1",
        "models": [{"id": "gpt-5.5"}],
    }
    service.call("PUT", f"/namespaces/{ns}/openai", body)  # runs use gpt-5.5
    assert service.call("GET", f"/namespaces/{ns}")["openai"]["default_model"] in ("gpt-5.5", None)


def test_the_installations_key_is_only_for_the_installations_models(service):
    key = new()
    service.call("POST", "/namespaces", {"key": key}, 201)
    for body in ({"models": [{"id": "expensive"}]}, {"models": MODELS}):
        got = error(service, "PUT", f"/namespaces/{key}/openai", body)
        assert "need an own api_key" in got["message"] and got["details"]["models"] == [
            body["models"][-1]["id"]
        ]
    more = {"id": "gpt-5.6-terra", "efforts": ["low", "xhigh", "max"], "default_effort": "max"}
    got = error(service, "PUT", f"/namespaces/{key}/openai", {"models": [more]})
    assert got["details"] == {"models": ["gpt-5.6-terra"], "efforts": ["xhigh", "max"]}
    assert "need an own api_key: xhigh, max" in got["message"] and "low, medium, high" in got["message"]
    own = service.call(
        "PUT", f"/namespaces/{key}/openai", {"models": MODELS[:1]}
    )  # OPENAI_MODELS has this one
    assert (own["key_source"], own["default_model"]) == ("installation", "gpt-5.6-terra")
    told = error(service, "PUT", f"/namespaces/{key}/agents/coder", {"name": "C"}, 409)
    assert told["code"] == "openai_not_configured" and f"PUT /v1/namespaces/{key}/openai" in told["message"]


# ---- authz-svc ----
def test_the_authz_settings_of_a_namespace(service):
    ns, url = service.space(), f"{service.world}/authz/evaluation"
    put = service.call(
        "PUT",
        f"/namespaces/{ns}/authz",
        {"url": url, "token": "authz-token-123456", "actions": ["tool.call"]},
    )
    assert (put["url"], put["source"], put["token_set"], put["on_error"], put["actions"]) == (
        url,
        "namespace",
        True,
        "deny",
        ["tool.call"],
    )
    kept = service.call("PUT", f"/namespaces/{ns}/authz", {"url": url, "on_error": "ask"})
    assert kept["token_set"] and kept["on_error"] == "ask" and len(kept["actions"]) == 5
    assert service.call("PUT", f"/namespaces/{ns}/authz", {"url": f"{url}/2"})["token_set"]  # the same host
    moved = error(service, "PUT", f"/namespaces/{ns}/authz", {"url": "http://127.0.0.1:1/x"})
    assert moved["code"] == "invalid_request" and "send the token again" in moved["message"]
    assert service.call("PUT", f"/namespaces/{ns}/authz", {"url": url, "token": None})[
        "token_set"
    ], "the same host"
    bare = service.call("PUT", f"/namespaces/{ns}/authz", {"url": "http://127.0.0.1:1/x", "token": None})
    assert (bare["url"], bare["token_set"]) == (
        "http://127.0.0.1:1/x",
        False,
    ), "moved in one step, without a token"
    for bad in ("https://127.0.0.2/x", "http://authz.example.com/x", "ftp://127.0.0.1/x"):
        assert error(service, "PUT", f"/namespaces/{ns}/authz", {"url": bad})["code"] == "invalid_request"
    service.call("DELETE", f"/namespaces/{ns}/authz", want=204)
    assert service.call("GET", f"/namespaces/{ns}")["authz"] == {
        "url": None,
        "source": "none",
        "token_set": False,
    }


def test_a_new_namespace_refuses_the_same_authz_addresses(service):
    assert (
        alone(
            service, "POST", "/namespaces", {"key": new(), "authz": {"url": "https://127.0.0.2/x"}}
        ).status_code
        == 422
    )


# ---- delete ----
def test_deleting_needs_force_while_work_goes_on(service):
    ns = service.space()
    service.agent(ns)
    service.call("PUT", f"/namespaces/{ns}/skills/style", {"body": "Be brief."})
    g = service.group(ns, [task("long", "SLEEP: 60"), task("after", "ANSWER: x", depends_on=["long"])])
    service.until(lambda: service.ended(ns, g, 0), lambda x: x["tasks"][0]["run_status"] == "running")
    got = error(service, "DELETE", f"/namespaces/{ns}", want=409)
    assert (got["code"], got["details"]) == (
        "conflict",
        {"task_groups": 1, "runs": 1},
    ) and "force=true" in got["message"]
    assert service.ended(ns, g, 0)["status"] == "running"

    ns_id = service.call("GET", f"/namespaces/{ns}")["id"]
    service.call("DELETE", f"/namespaces/{ns}", params={"force": True}, want=204)
    for path in ("", "/agents", f"/task-groups/{g['id']}"):
        service.call("GET", f"/namespaces/{ns}{path}", want=404)
    service.call("DELETE", f"/namespaces/{ns}", want=404)
    last = service.call("GET", "/audit", params={"action": "namespace.delete", "limit": 1})["items"][0]
    assert (last["target"], last["namespace_id"], last["actor"], last["detail"]) == (
        ns,
        ns_id,
        "admin",
        {"force": True},
    )

    again = service.call("POST", "/namespaces", {"key": ns}, 201)  # the same name, nothing of the old one
    assert again["id"] != ns_id and not again["openai"]["configured"]
    assert (
        service.call("GET", f"/namespaces/{ns}/agents")
        == service.call("GET", f"/namespaces/{ns}/task-groups")
        == {"items": []}
    )
    assert all(s["scope"] == "installation" for s in service.call("GET", f"/namespaces/{ns}/skills")["items"])
    service.call("DELETE", f"/namespaces/{ns}", want=204)


# ---- audit ----
def test_the_audit_list_says_who_changed_what(service):
    ns = service.space()
    made = service.call(
        "POST",
        "/clients",
        {"name": f"ci-{uuid.uuid4().hex[:6]}", "scopes": ["configure"], "namespaces": [ns]},
        201,
    )
    for path, body in (("", {"labels": {"team": "a"}}), ("", {"name": "Two"})):
        service.call("PATCH", f"/namespaces/{ns}{path}", body, key=made["key"])
    service.call("PUT", f"/namespaces/{ns}/skills/style", {"body": "Be brief."}, key=made["key"])

    def audit(**params) -> list[dict]:
        return service.call("GET", f"/namespaces/{ns}/audit", params=params, key=made["key"])["items"]

    every = audit()
    assert [e["action"] for e in every] == [
        "skill.put",
        "namespace.change",
        "namespace.change",
        "namespace.create",
    ]
    assert [e["actor"] for e in every] == [made["name"]] * 3 + ["admin"] and {
        e["outcome"] for e in every
    } == {"ok"}
    assert every[2]["detail"] == {"labels": {"team": "a"}} and audit(limit=1) == every[:1]
    assert audit(action="namespace.") == every[1:] and audit(action="%") == audit(outcome="deny") == []
    assert audit(before=every[1]["at"]) == every[2:]
    assert {e["namespace_id"] for e in service.call("GET", "/audit", params={"limit": 500})["items"]} > {
        every[0]["namespace_id"]
    }
    for bad in ({"limit": 0}, {"limit": 501}, {"before": "yesterday"}):
        service.call("GET", f"/namespaces/{ns}/audit", params=bad, want=422)


# ---- secrets ----
def test_no_secret_is_ever_shown_logged_or_stored_readable(service):
    ns = service.space(authz={"url": f"{service.world}/authz/evaluation", "token": "authz-secret-abcdef"})
    service.billing(ns)
    for kind, key, body in (("repositories", "shop",
            {"url": f"{service.world}/acme/shop", "pull_requests": False, "token": "repo-secret-abcdef"}),
                            ("plugins", "lint",
                            {"marketplace": f"{service.world}/acme/p", "plugin": "lint",
                            "token": "plug-secret-abcdef"})):  # fmt: skip
        shown = service.call("PUT", f"/namespaces/{ns}/{kind}/{key}", body)
        assert shown["secret_set"] and shown["secret_hint"] == "…cdef"
    secrets = [
        OPENAI_KEY,
        "authz-secret-abcdef",
        "svc-secret-1234567890",
        "repo-secret-abcdef",
        "plug-secret-abcdef",
    ]
    paths = [
        f"/namespaces/{ns}{p}"
        for p in ("", "/audit", "/services", "/services/billing", "/repositories", "/plugins")
    ]
    texts = [
        str(service.call("GET", p))
        for p in (*paths, "/namespaces", "/audit?limit=500", "/status", "/bootstrap")
    ]

    async def tables() -> list[str]:
        db = await asyncpg.connect(service.env["OCE_DATABASE_URL"].replace("+asyncpg", ""))
        try:
            return [
                str([dict(r) for r in await db.fetch(f"SELECT * FROM oce.{t}")])
                for t in ("spaces", "resources", "audit_events")
            ]
        finally:
            await db.close()

    texts += [(service.tmp / "svc.log").read_text(), *asyncio.run(tables())]
    assert ns in texts[0] and not [s[:8] for s in secrets for t in texts if s in t]


# ---- more that should not be a 500 ----
def test_a_key_that_looks_like_an_id_can_be_used_or_is_refused(service):
    key = "a" + str(uuid.uuid4())[1:]
    if alone(service, "POST", "/namespaces", {"key": key}).status_code == 201:
        assert alone(service, "GET", f"/namespaces/{key}").status_code == 200
        assert alone(service, "POST", "/namespaces", {"key": key}).status_code == 409


def test_a_nul_character_is_a_bad_request(service):
    got = [
        alone(service, "POST", "/namespaces", {"key": new(), "name": "a\0b"}),
        alone(service, "GET", "/namespaces/a%00b"),
    ]
    assert [r.status_code for r in got] in ([422, 404], [422, 422])


def test_a_secret_or_a_number_that_cannot_be_stored_is_a_bad_request(service):
    ns, w, tries = service.space(), service.world, {}
    service.agent(ns)
    tool = {"name": "find", "description": "Find", "path": "/find"}
    for bad in ("abcdefghijk\0lm", "abcdefghijk\ud800"):
        for path, body in (("openai", {"api_key": bad, "verify": False}),
                           ("authz", {"url": f"{w}/authz/evaluation", "token": bad}),
                           ("services/crm", {"base_url": w, "secret": bad, "auth": {"type": "bearer"}, "tools": [tool]}),
                           ("plugins/lint", {"marketplace": f"{w}/a/b", "plugin": "x", "token": bad}),
                           ("repositories/shop", {"url": f"{w}/a/b", "pull_requests": False, "token": bad})):  # fmt: skip
            r = alone(service, "PUT", f"/namespaces/{ns}/{path}", body)
            tries[path, bad] = r.status_code, "abcdefgh" in r.text
    for number in (float("nan"), float("inf")):
        for path, body in (("agents/coder/ask", {"message": "x"}),
                           ("task-groups", {"name": "W", "tasks": [task("one", "ANSWER: x")]})):  # fmt: skip
            r = alone(service, "POST", f"/namespaces/{ns}/{path}", body | {"metadata": {"a": number}})
            tries[path, str(number)] = r.status_code, False
    assert set(tries.values()) == {(422, False)}, tries


def test_two_calls_at_once_for_a_new_item(service):
    ns, wrong = service.space(), {}

    def together(method: str, path: str, body: dict) -> list[int]:
        with ThreadPoolExecutor(6) as pool:
            return sorted(pool.map(lambda _: alone(service, method, path, body).status_code, range(6)))

    for i in range(3):
        for path, body in ((f"agents/a{i}", {"name": "A"}), (f"skills/s{i}", {"body": "x"})):
            if (got := together("PUT", f"/namespaces/{ns}/{path}", body)) != [200] * 6:
                wrong[path] = got
        if (got := together("POST", "/namespaces", {"key": new()})) != [201] + [409] * 5:
            wrong[f"namespace {i}"] = got
    assert not wrong
