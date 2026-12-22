"""API clients: their keys, their scopes against every route of /v1, and that nobody can give himself more."""

import uuid
from concurrent.futures import ThreadPoolExecutor

import httpx

from .conftest import ADMIN, task

SOME_ID = "00000000-0000-4000-8000-000000000000"
SCOPES = {"read": {"read"}, "run": {"read", "run"}, "configure": {"read", "configure"},
          "admin": {"read", "run", "configure", "admin"}}  # fmt: skip


def client(service, *scopes: str, namespaces: list[str] | None = None) -> str:
    """A new client's key."""
    body = {"name": f"c-{uuid.uuid4().hex[:8]}", "scopes": list(scopes), "namespaces": namespaces}
    return service.call("POST", "/clients", body, 201)["key"]


def routes(service) -> list[tuple[str, str]]:
    """Every (method, path template) that the API documents."""
    paths = service.call("GET", "/openapi.json")["paths"]
    return [(m.upper(), p) for p, item in paths.items() for m in item]


def fill(path: str, namespace: str) -> str:
    path = path.replace("{namespace}", namespace).replace("{path}", "agents")
    for name in ("client_id", "run_id", "group_id", "approval_id"):
        path = path.replace(f"{{{name}}}", SOME_ID)
    return "/".join("nope" if p.startswith("{") else p for p in path.split("/"))


def ask(service, method: str, path: str, key: str | None) -> httpx.Response:
    """With an empty body, so nothing is ever made."""
    body = {} if method in ("POST", "PUT", "PATCH") else None
    return service.http.request(method, path, json=body, headers={"x-api-key": key or ""})


def scope_of(method: str, path: str) -> str:
    """The scope a route needs, as docs/OCE-API.md and app/control/auth.py say it."""
    if path.startswith(("/clients", "/occ/", "/audit", "/bootstrap")):
        return "admin"
    if path.endswith("/authz") and method != "GET":
        return "admin"
    if method == "GET":
        return "configure" if path.endswith("/audit") else "read"
    acts = ("/ask", "/runs/", "/task-groups", "/deliveries/", "}/control")
    return "run" if any(x in path for x in acts) else "configure"


def code(r: httpx.Response) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def test_a_key_is_shown_once_and_works_until_it_is_rotated_or_deleted(service):
    name = f"shop {uuid.uuid4().hex[:6]}"
    made = service.call("POST", "/clients", {"name": name, "scopes": ["run", "read", "run"]}, 201)
    old = made["key"]
    assert old.startswith("dok_") and len(old) >= 40 and made["key_hint"] == "…" + old[-4:]
    assert (made["scopes"], made["namespaces"], made["status"]) == (["read", "run"], None, "active")
    service.call("GET", "/namespaces", key=old)

    rotated = service.call("POST", f"/clients/{made['id']}/rotate")
    new = rotated.pop("key")
    assert new != old and rotated["id"] == made["id"] and rotated["scopes"] == ["read", "run"]
    service.call("GET", "/namespaces", key=old, want=401)
    service.call("GET", "/namespaces", key=new)

    listed = service.call("GET", "/clients")["items"]
    assert [c for c in listed if c["id"] == made["id"]] == [rotated]
    audit = service.call("GET", "/audit", params={"action": "client."})["items"]
    assert [e["action"] for e in audit if e["target"] == name] == ["client.rotate", "client.put"]
    for text in (str(listed), str(audit), (service.tmp / "svc.log").read_text()):
        assert old not in text and new not in text and "hash" not in text

    service.call("DELETE", f"/clients/{made['id']}", want=204)
    service.call("GET", "/namespaces", key=new, want=401)
    for method, path in (("DELETE", ""), ("POST", "/rotate")):
        assert (
            service.call(method, f"/clients/{made['id']}{path}", want=404)["error"]["message"]
            == "client not found"
        )


def test_a_bad_client_is_refused(service):
    name = f"dup-{uuid.uuid4().hex[:6]}"
    service.call("POST", "/clients", {"name": name, "scopes": ["read"]}, 201)
    again = service.call("POST", "/clients", {"name": name, "scopes": ["admin"]}, 409)["error"]
    assert again["code"] == "conflict" and "rotate its key" in again["message"]
    for body, field in (({"name": "x y", "scopes": []}, "scopes"), ({"name": "x y"}, "scopes"),
            ({"scopes": ["read"]}, "name"),
                        ({"name": "x y", "scopes": ["root"]}, "scopes.0"),
                        ({"name": "x y", "scopes": ["read"], "key": "mine"}, "key"),
                        ({"name": "x y", "scopes": ["read"], "namespaces": ["A B"]},
                        "namespaces.0")):  # fmt: skip
        error = service.call("POST", "/clients", body, 422)["error"]
        assert error["code"] == "invalid_request" and [d["field"] for d in error["details"]] == [field]
    service.call("DELETE", "/clients/not-a-uuid", want=422)


def test_no_key_or_a_wrong_one_is_401_everywhere(service):
    ns = service.space()
    for method, path in routes(service):
        for key in (None, "dok_wrong"):
            r = ask(service, method, fill(path, ns), key)
            assert code(r) == (401, "unauthorized") and r.headers["www-authenticate"] == "ApiKey", (
                method,
                path,
            )


def test_the_key_may_also_come_as_a_bearer_token(service):
    key = client(service, "read")
    for headers, want in (({"authorization": f"Bearer {key}"}, 200),
            ({"authorization": f"bearer  {key}"}, 200),
                          ({"authorization": f"Basic {key}"}, 401),
                          ({"authorization": f"Bearer {key}", "x-api-key": "wrong"}, 401),
                          ({"x-api-key": key}, 200), ({"x-api-key": key[:-1]}, 401),
                          ({"x-api-key": key.swapcase()}, 401)):  # fmt: skip
        assert httpx.get(f"{service.base}/v1/namespaces", headers=headers).status_code == want, headers


def test_each_scope_opens_its_routes_and_no_other(service):
    keys = {s: client(service, s) for s in SCOPES}
    every, wrong = routes(service), []
    assert len(every) > 60 and {scope_of(*r) for r in every} == set(SCOPES)
    for method, path in every:
        for scope, key in keys.items():
            r = ask(service, method, fill(path, "no-such-namespace"), key)
            if (scope_of(method, path) in SCOPES[scope]) == (r.status_code == 403) or r.status_code in (
                401,
                500,
            ):
                wrong.append((scope, method, path, r.status_code))
            elif r.status_code == 403:
                assert code(r) == (403, "forbidden")
    assert not wrong


def test_a_client_of_one_namespace_gets_404_for_every_other(service):
    mine, other = service.space(), service.space()
    service.agent(other)
    other_id = service.call("GET", f"/namespaces/{other}")["id"]
    key = client(service, "read", "run", "configure", namespaces=[mine, "comes-later"])
    inside = [(m, p) for m, p in routes(service) if "{namespace}" in p and scope_of(m, p) != "admin"]
    for method, path in inside:
        if (method, path) == ("DELETE", "/namespaces/{namespace}"):
            continue  # below
        for ref in (other, other_id):
            r = ask(service, method, fill(path, ref), key)
            assert (
                code(r) == (404, "not_found")
                and r.json()["error"]["message"] == f"namespace '{ref}' not found"
            ), (method, path)
    assert [n["key"] for n in service.call("GET", "/namespaces", key=key)["items"]] == [mine]
    for method, path, body in (("POST", "/namespaces", {"key": "comes-later"}),
            ("DELETE", f"/namespaces/{mine}", None),
                               ("DELETE", f"/namespaces/{other}", None)):  # fmt: skip
        error = service.call(method, path, body, 403, key=key)["error"]
        assert error["code"] == "forbidden" and "limited to its namespaces" in error["message"]

    service.call(
        "PUT", f"/namespaces/{mine}/skills/style", {"body": "Be brief."}, key=key
    )  # its own works, by id too
    service.call(
        "GET", f"/namespaces/{service.call('GET', f'/namespaces/{mine}')['id']}/skills/style", key=key
    )
    service.call("GET", f"/namespaces/{other}/agents/coder")


def test_a_client_without_any_namespace_sees_none(service):
    ns, key = service.space(), client(service, "read", namespaces=[])
    assert service.call("GET", "/namespaces", key=key) == {"items": []}
    service.call("GET", f"/namespaces/{ns}", key=key, want=404)


def test_scopes_work_for_real_calls(service):
    ns = service.space()
    service.agent(ns)
    run, configure, read = (client(service, s, namespaces=[ns]) for s in ("run", "configure", "read"))
    body = {"name": "Work", "tasks": [task("one", "ANSWER: ok")]}
    for key in (configure, read):
        assert (
            "scope 'run'"
            in service.call("POST", f"/namespaces/{ns}/task-groups", body, 403, key=key)["error"]["message"]
        )
    g = service.call("POST", f"/namespaces/{ns}/task-groups", body, 201, key=run)
    assert (
        service.call("GET", f"/namespaces/{ns}/task-groups/{g['id']}", key=read, params={"wait_s": 30})[
            "status"
        ]
        == "succeeded"
    )
    for key in (run, read):
        assert (
            "scope 'configure'"
            in service.call("PUT", f"/namespaces/{ns}/agents/new", {"name": "N"}, 403, key=key)["error"][
                "message"
            ]
        )
    service.call("PUT", f"/namespaces/{ns}/agents/new", {"name": "N"}, key=configure)


def test_nobody_gives_himself_more(service):
    ns = service.space()
    before = service.call("GET", f"/namespaces/{ns}")
    made = service.call(
        "POST",
        "/clients",
        {"name": f"me-{uuid.uuid4().hex[:6]}", "scopes": ["read", "run", "configure"]},
        201,
    )
    key, authz = made["key"], {"url": f"{service.world}/authz/evaluation"}
    tries = [
        ("POST", "/clients", {"name": "more", "scopes": ["admin"]}), ("GET", "/clients", None),
        ("POST", f"/clients/{made['id']}/rotate", None), ("DELETE", f"/clients/{made['id']}", None),
        ("PATCH", f"/namespaces/{ns}", {"name": "x", "limits": {"max_tasks_per_group": 1000}}),
        ("PATCH", f"/namespaces/{ns}", {"limits": {}}),
        ("POST", "/namespaces", {"key": "more-limits", "limits": {"max_running_runs": 400}}),
        ("POST", "/namespaces", {"key": "own-authz", "authz": authz}),
        ("PUT", f"/namespaces/{ns}/authz", authz),
        ("DELETE", f"/namespaces/{ns}/authz", None), ("GET", "/audit", None), ("POST", "/bootstrap", None),
        ("GET", "/occ/agents", None),
    ]  # fmt: skip
    for method, path, body in tries:
        error = service.call(method, path, body, 403, key=key)["error"]
        assert error["code"] == "forbidden" and "admin" in error["message"], (method, path)
    assert service.call("GET", f"/namespaces/{ns}") == before
    for key_ in ("more-limits", "own-authz"):
        service.call("GET", f"/namespaces/{key_}", want=404)


def test_an_admin_client_is_as_good_as_the_first_key(service):
    ns, key = service.space(), client(service, "admin", namespaces=["only-this"])
    made = service.call(
        "POST", "/clients", {"name": f"by-admin-{uuid.uuid4().hex[:6]}", "scopes": ["read"]}, 201, key=key
    )
    service.call("PATCH", f"/namespaces/{ns}", {"limits": {"max_tasks_per_group": 3}}, key=key)
    service.call("DELETE", f"/namespaces/{ns}", key=key, want=204)
    service.call("DELETE", f"/clients/{made['id']}", key=key, want=204)


def test_errors_have_one_shape_and_the_api_describes_itself_without_a_key(service):
    assert service.call("GET", "/nothing", want=404)["error"]["code"] == "not_found"
    assert service.call("PUT", "/clients", {}, want=405)["error"]["code"] == "method_not_allowed"
    r = service.http.post("/namespaces", content=b"{", headers={"content-type": "application/json"})
    assert code(r) == (422, "invalid_request")
    with httpx.Client(base_url=f"{service.base}/v1") as nobody:
        spec = nobody.get("/openapi.json").json()
        assert nobody.get("/docs").status_code == 200
    assert not [p for p in spec["paths"] if p.startswith(("/rpc", "/mcp", "/sandbox"))] and ADMIN not in str(
        spec
    )


def test_a_body_that_is_too_large_is_413(service):
    r = httpx.post(f"{service.base}/v1/namespaces", content=b" " * (13 * 1024 * 1024), timeout=60,
                   headers={"x-api-key": ADMIN, "content-type": "application/json"})  # fmt: skip
    assert code(r) == (413, "too_large")


def test_one_name_is_given_once_when_two_ask_at_the_same_time(service):
    for _ in range(3):
        body = {"name": f"race-{uuid.uuid4().hex[:6]}", "scopes": ["read"]}
        with ThreadPoolExecutor(6) as pool:
            got = list(pool.map(lambda _, b=body: httpx.post(f"{service.base}/v1/clients", json=b,
                headers={"x-api-key": ADMIN}), range(6)))  # fmt: skip
        assert sorted(r.status_code for r in got) == [201, 409, 409, 409, 409, 409]
