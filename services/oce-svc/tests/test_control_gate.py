"""The door of `/v1` (app/control/router.py) and its errors (app/control/errors.py), R91: who gets in before a body is
read, what an error looks like, what reaches the log, and what the OpenAPI document says about all of it."""

import asyncio
import json
import logging
from types import SimpleNamespace as NS

import pytest
from app.control import auth, errors, router, schemas
from app.control.errors import ApiError
from fastapi.exceptions import RequestValidationError
from pydantic import ValidationError
from sqlalchemy.exc import DBAPIError, IntegrityError, StatementError

KEY = "k" * 32
SECRET = "hunter2-not-in-any-pattern"


@pytest.fixture
def api(monkeypatch):
    """`api(method, path, *body parts, headers…)` → (status, JSON body, how many parts of the body were read)."""

    async def identify(key):
        return auth.ROOT if key == KEY else None

    monkeypatch.setattr(auth, "api_off", lambda: None)
    monkeypatch.setattr(auth, "identify", identify)
    app = router.create()

    @app.post("/test/{kind}")
    async def fail(kind: str, body: dict):
        raise (
            RuntimeError(f"the statement held {SECRET}")
            if kind == "bug"
            else ApiError(409, "conflict", "taken")
        )

    def call(method: str, path: str, *body: bytes, key: str | None = KEY, length: int | None = None):
        sent, read = [], []

        async def receive():
            read.append(1)
            return {"type": "http.request", "body": body[len(read) - 1], "more_body": len(read) < len(body)}

        async def send(msg):
            sent.append(msg)

        headers = [(b"content-type", b"application/json")]
        headers += [(b"x-api-key", key.encode())] if key else []
        headers += [(b"content-length", str(length).encode())] if length else []
        path, _, query = path.partition("?")
        asyncio.run(app({"type": "http", "method": method, "path": f"/v1{path}", "root_path": "/v1", "headers": headers,
                         "query_string": query.encode(), "scheme": "http", "server": ("x", 80)}, receive, send))  # fmt: skip
        return sent[0]["status"], json.loads(sent[1]["body"]), len(read)

    return call


def test_without_a_key_nothing_of_the_body_is_read(api):
    for path in ("/namespaces", "/nothing", "/occ/agents", "/docs/x"):
        status, body, read = api("POST", path, b"[{},{}]", key=None)
        assert (status, body["error"]["code"], read) == (401, "unauthorized", 0), path
    assert api("POST", "/namespaces", b"{}", key="wrong")[0] == 401
    status, body, _ = api("GET", "/openapi.json", key=None)
    assert status == 200 and "/clients" in body["paths"]


def test_a_body_over_the_limit_is_413_however_it_is_sent(api, monkeypatch):
    monkeypatch.setattr(router, "MAX_BODY", 2 * 1024 * 1024)
    half = b" " * (1024 * 1024)
    told, streamed = api("POST", "/test/x", b"{}", length=3 * 1024 * 1024), api(
        "POST", "/test/x", half, half, b"{}"
    )
    assert (told[2], streamed[2]) == (0, 3)
    for status, body, _ in (told, streamed):
        assert (status, body["error"]["code"], body["error"]["message"]) == (
            413, "too_large", "the body is larger than 2 MB")  # fmt: skip
    assert api("POST", "/test/x", half, b"{}")[0] == 409  # it was read


def test_a_nul_character_in_the_address_is_a_bad_request(api):
    for path in ("/namespaces/a\0b", "/namespaces?label=a=%00"):
        assert api("GET", path)[0] == 422, path


def test_an_unexpected_error_is_answered_in_the_same_shape_and_logged_without_its_text(api, caplog):
    caplog.set_level(logging.DEBUG)
    status, body, _ = api("POST", "/test/bug", b"{}")
    assert (status, body["error"]["code"]) == (500, "internal") and SECRET not in json.dumps(body)
    assert "test_control_gate.py" in caplog.text  # where it happened
    e = IntegrityError("insert …", {"text": SECRET}, NS(sqlstate="23502"))
    assert SECRET in str(e) and errors.convert(e).status == 500
    assert "unexpected IntegrityError" in caplog.text and SECRET not in caplog.text.split("IntegrityError")[1]
    caplog.clear()  # asyncpg quotes the value that it could not send
    quoted = ValueError(f"invalid input for query argument $2: '{SECRET}'")
    for e in (DBAPIError("insert …", {}, quoted), StatementError("no", "insert …", {"text": SECRET}, quoted)):
        assert SECRET in str(e) and errors.convert(e).status == 500
    assert caplog.text.count("ValueError, sqlstate None") == 2 and SECRET not in caplog.text


def test_a_second_insert_of_the_same_thing_is_a_conflict():
    e = errors.convert(IntegrityError("insert …", {}, NS(sqlstate="23505")))
    assert (e.status, e.code) == (409, "conflict")


def test_an_error_names_the_field_as_the_caller_wrote_it():
    def named(*loc) -> str:
        return errors.convert(RequestValidationError([{"loc": loc, "msg": "no"}])).details[0]["field"]

    assert named("body", "tools", 0, "path") == "tools.0.path"
    assert (named("body", "body"), named("path", "agent"), named("query", "query"), named("body")) == (
        "body", "agent", "query", "")  # fmt: skip
    with pytest.raises(ValidationError) as e:  # the bootstrap file: no request, so nothing is cut off
        schemas.SkillIn(body="x" * 100_001)
    assert errors.convert(e.value).details[0]["field"] == "body"


def test_the_openapi_document_says_what_really_comes_back():
    spec = router.create().openapi()
    assert "HTTPValidationError" not in spec["components"]["schemas"]
    for path, item in spec["paths"].items():
        for method, op in item.items():
            got = op["responses"]
            for status in ("4XX", "5XX"):
                ref = got[status]["content"]["application/json"]["schema"]["$ref"]
                assert ref == "#/components/schemas/ErrorOut", (method, path)
    at = "/namespaces/{namespace}"
    ask, group = f"{at}/agents/{{agent}}/ask", f"{at}/task-groups"
    for path, good in (
        (ask, {"200", "202"}),
        (group, {"200", "201"}),
        ("/clients", {"201"}),
        (f"{at}/authz/check", {"200"}),
    ):
        assert {s for s in spec["paths"][path]["post"]["responses"] if s[0] == "2"} == good, path
    shape = errors.ErrorOut.model_validate(
        json.loads(errors.answer(errors.invalid("no", [{"field": "a"}])).body)
    )
    assert (shape.error.code, shape.error.details) == ("invalid_request", [{"field": "a"}])
