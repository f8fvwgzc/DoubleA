"""Service adapters: what a company service really gets for a tool call, and what the agent gets back."""

import contextlib
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from .conftest import task

SECRET = "shop-secret-/abc+def/1234567890"  # with `/`, like most base64 secrets
TEXT, INT, BOOL = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}


class Site:
    """An HTTP server in this process. `answer(request)` gives (status, headers, body); `got` holds the
    requests, with the path as it came over the wire."""

    def __init__(self, answer):
        self.got: list[dict] = []
        site = self

        class Handler(BaseHTTPRequestHandler):
            def reply(self):
                n = int(self.headers.get("content-length") or 0)
                req = {
                    "method": self.command,
                    "target": self.path,
                    "body": self.rfile.read(n).decode(),
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                }
                site.got.append(req)
                status, headers, body = answer(req)
                raw = (
                    body
                    if isinstance(body, bytes)
                    else (body if isinstance(body, str) else json.dumps(body)).encode()
                )
                self.send_response(status)
                for k, v in {
                    "content-type": "application/json",
                    "content-length": str(len(raw)),
                    **headers,
                }.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(raw)

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = reply

            def log_message(self, *_):
                pass

            def handle(self):
                with contextlib.suppress(OSError):  # the caller did not wait for the answer
                    super().handle()

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()


late = threading.Event()  # what the `slow` answer waits for


def shop(req: dict):
    """The first part of the path says what comes back."""
    kind, sent = req["target"].split("?")[0].split("/")[2], req["headers"].get("x-api-key") or ""
    match kind:
        case "slow":
            late.wait(20)
        case "fail":
            return 503, {}, {"detail": "closed today"}
        case "away":
            return 302, {"location": "/api/secret-place"}, {}
        case "text":
            return 200, {"content-type": "text/plain"}, "just words"
        case "long":
            return 200, {}, {"text": "x" * 40_000}
        case "huge":
            return 200, {}, {"text": "x" * 2_100_000}
        case "nothing":
            return 204, {}, b""
        case "leak":
            return 200, {}, {"you sent": sent, f"key {sent}": [sent], "text": f"({sent})"}
        case "leak-escaped":  # PHP and others write `/` as `\/`
            return 200, {}, json.dumps({"you sent": sent}).replace("/", "\\/")
    return 200, {}, {"ok": True}


def op(name: str, method: str, path: str, required=(), **props) -> dict:
    schema = {"type": "object", "properties": props, "required": list(required)}
    return {"name": name, "description": name, "method": method, "path": path, "params": schema}


ODD = ("fail", "away", "text", "long", "huge", "nothing", "leak", "leak-escaped")
TOOLS = [
    op(
        "find",
        "GET",
        "/items/{id}/parts",
        ["id"],
        id=TEXT,
        limit=INT,
        open=BOOL,
        tags={"type": "array"},
        q=TEXT,
    ),
    op(
        "make",
        "POST",
        "/items/{id}",
        ["id"],
        id=TEXT,
        amount=INT,
        kind={**TEXT, "enum": ["big", "small"]},
        price={"type": "number"},
        more={"type": "object"},
        open=BOOL,
    ),
    op("change", "PATCH", "/items/{id}", ["id"], id=INT, amount=INT),
    op("replace", "PUT", "/items", amount=INT),
    op("remove", "DELETE", "/items/{id}", ["id"], id=TEXT, force=BOOL),
    *(op(k.replace("-", "_"), "GET", f"/{k}") for k in ODD),
]


def adapter(service, ns: str, key: str, url: str, want: int = 200, **more) -> dict:
    body = {
        "base_url": f"{url}/api",
        "tools": TOOLS,
        "auth": {"type": "header", "header": "X-Api-Key"},
        "secret": SECRET,
    }
    return service.call("PUT", f"/namespaces/{ns}/services/{key}", body | more, want)


def use(service, ns: str, *calls: tuple[str, dict], agent: str = "coder", **more) -> list[dict]:
    """What the model gets for each (tool, arguments), from one run."""
    steps = "\n".join(f"TOOL: {name} {json.dumps(args)}" for name, args in calls)
    g = service.ended(ns, service.group(ns, [task("work", steps, agent=agent)], **more))
    assert g["status"] == "succeeded", g
    full = service.call("GET", f"/namespaces/{ns}/task-groups/{g['id']}/tasks/work")
    return [json.loads(line) for line in full["output"].splitlines()]


@pytest.fixture(scope="module")
def site():
    late.clear()
    with Site(shop) as s:
        yield s
        late.set()


@pytest.fixture(scope="module")
def ns(service, site):
    ns = service.space()
    adapter(service, ns, "shop", site.url)
    service.agent(ns, tools=["shop.*"])
    return ns


def test_arguments_go_into_the_path_the_query_or_the_body(service, site, ns):
    first = len(site.got)
    out = use(
        service,
        ns,
        ("shop__find", {"id": "a1", "limit": 5, "open": True, "tags": ["x", "y"], "q": "a&b=c d"}),
        (
            "shop__make",
            {"id": "a1", "amount": 3, "price": 1.5, "more": {"k": [1, None]}, "open": False, "kind": None},
        ),
        ("shop__change", {"id": 7, "amount": 0}),
        ("shop__replace", {}),
        ("shop__remove", {"id": "a1", "force": True}),
        user="eve\r\nX-Evil: 1",
    )
    assert out == [{"status": 200, "data": {"ok": True}}] * 5
    find, make, change, replace, remove = site.got[first:]
    assert find["method"] == "GET" and find["target"].startswith("/api/items/a1/parts?") and not find["body"]
    for part in ("limit=5", "open=true", "q=a%26b%3Dc", "tags=%5B%22x%22"):
        assert part in find["target"], part
    assert (make["method"], make["target"]) == ("POST", "/api/items/a1")
    assert json.loads(make["body"]) == {"amount": 3, "price": 1.5, "more": {"k": [1, None]}, "open": False}
    assert (change["method"], change["target"], json.loads(change["body"])) == (
        "PATCH",
        "/api/items/7",
        {"amount": 0},
    )
    assert (replace["method"], replace["target"], json.loads(replace["body"])) == ("PUT", "/api/items", {})
    assert (remove["method"], remove["target"], remove["body"]) == ("DELETE", "/api/items/a1?force=true", "")

    h = make["headers"]
    assert (h["x-oce-namespace"], h["x-oce-agent"], h["x-api-key"]) == (ns, "coder", SECRET)
    assert service.call("GET", f"/namespaces/{ns}/runs/{h['x-oce-run']}")["status"] == "succeeded"
    assert h["x-oce-user"] == "eve%0D%0AX-Evil: 1" and "x-evil" not in h


def test_a_value_never_changes_the_path(service, site, ns):
    first = len(site.got)
    bad = ["..", ".", "", "  ", " .. "]
    good = {
        "../../admin": "..%2F..%2Fadmin",
        "a/b": "a%2Fb",
        "%2e%2e": "%252e%252e",
        "x?all=1#y": "x%3Fall%3D1%23y",
        "a\\..\\b": "a%5C..%5Cb",
        "//evil.example": "%2F%2Fevil.example",
        "é;x=1": "%C3%A9%3Bx%3D1",
    }
    out = use(service, ns, *(("shop__make", {"id": v}) for v in [*bad, *good]))
    assert out[: len(bad)] == [{"error": "argument 'id' must not be empty"}] * len(bad)
    assert [r["target"] for r in site.got[first:]] == [f"/api/items/{v}" for v in good.values()]


def test_wrong_arguments_never_reach_the_service(service, site, ns):
    first = len(site.got)
    wrong = {
        "missing argument 'id'": {},
        "unknown argument 'x'": {"id": "a", "x": 1},
        "argument 'id' must be string": {"id": 5},
        "argument 'amount' must be integer": {"id": "a", "amount": "5"},
        "argument 'price' must be number": {"id": "a", "price": True},
        "argument 'open' must be boolean": {"id": "a", "open": 1},
        "argument 'more' must be object": {"id": "a", "more": []},
        "argument 'kind' must be one of": {"id": "a", "kind": "huge"},
    }
    out = use(
        service,
        ns,
        *(("shop__make", a) for a in wrong.values()),
        ("shop__make", {"id": None}),
        ("shop__make", {"id": "a", "amount": True}),
        ("shop__make", ["a"]),
    )
    for text, got in zip(wrong, out, strict=False):
        assert text in got["error"], (text, got)
    assert out[-3:] == [
        {"error": "missing argument 'id'"},
        {"error": "argument 'amount' must be integer"},
        {"error": "arguments must be a JSON object"},
    ]
    assert len(site.got) == first


def test_odd_answers_come_back_as_they_are_but_with_a_limit(service, site, ns):
    first = len(site.got)
    names = ("fail", "away", "text", "long", "huge", "nothing")
    fail, away, words, long, huge, nothing = use(service, ns, *((f"shop__{n}", {}) for n in names))
    assert fail == {"error": "the service answered 503", "status": 503, "data": {"detail": "closed today"}}
    assert away["error"] == "the service answered 302" and "secret-place" not in json.dumps(away)
    assert [r["target"] for r in site.got[first:]] == [
        f"/api/{n}" for n in names
    ]  # the redirect was not followed
    assert words == {"status": 200, "data": "just words"}
    assert long["data"].endswith("… (cut)") and len(long["data"]) < 31_000
    assert huge == {"error": "shop: the answer is larger than 2 MB"}
    assert nothing["status"] == 204 and "error" not in nothing


def test_a_service_that_is_slow_or_gone_is_an_answer_not_a_crash(service, site, ns):
    with Site(shop) as gone:
        pass
    adapter(service, ns, "slow", site.url, timeout_s=1, tools=[op("wait", "GET", "/slow")])
    adapter(service, ns, "gone", gone.url)
    service.agent(ns, "patient", tools=["slow.*", "gone.*"])
    slow, away = use(service, ns, ("slow__wait", {}), ("gone__text", {}), agent="patient")
    assert slow == {"error": "slow: no answer within 1 s"}
    assert away["error"].startswith("gone: not reachable")


def test_every_auth_type_sends_only_its_own_header(service, site, ns):
    adapter(service, ns, "open", site.url, auth={"type": "none"}, secret=None)
    adapter(service, ns, "token", site.url, auth={"type": "bearer"})
    service.agent(ns, "caller", tools=["*"])
    first = len(site.got)
    use(service, ns, *((f"{s}__text", {}) for s in ("open", "token", "shop")), agent="caller")
    none, bearer, header = (r["headers"] for r in site.got[first:])
    assert not {"authorization", "x-api-key"} & none.keys()
    assert bearer["authorization"] == f"Bearer {SECRET}" and "x-api-key" not in bearer
    assert header["x-api-key"] == SECRET and "authorization" not in header


def test_a_secret_is_never_shown(service, site, ns):
    shown = adapter(service, ns, "shop", site.url, secret=None)  # not sent: the stored one is kept
    assert (shown["secret_set"], shown["secret_hint"]) == (True, "…7890")
    (leak,) = use(service, ns, ("shop__leak", {}))
    assert leak["data"] == {
        "you sent": "[redacted]",
        "key [redacted]": ["[redacted]"],
        "text": "([redacted])",
    }
    assert site.got[-1]["headers"]["x-api-key"] == SECRET
    run = service.call("GET", f"/namespaces/{ns}/runs")["items"][0]["id"]
    everywhere = [service.call("GET", f"/namespaces/{ns}{p}") for p in (
        "/services", "/services/shop", "/audit", "/runs", f"/runs/{run}", f"/runs/{run}/events")]  # fmt: skip
    assert SECRET not in json.dumps(everywhere) + (service.tmp / "svc.log").read_text()
    assert "[redacted]" in everywhere[-1]


def test_a_secret_is_cut_out_also_when_the_json_escapes_it(service, ns):
    (leak,) = use(service, ns, ("shop__leak_escaped", {}))
    assert SECRET not in json.dumps(leak)


def test_a_short_secret_is_refused_or_cut_out(service, site, ns):
    body = {
        "base_url": f"{site.url}/api",
        "tools": TOOLS,
        "auth": {"type": "header", "header": "X-Api-Key"},
        "secret": "pin4711",
    }
    saved = service.call("PUT", f"/namespaces/{ns}/services/short", body, None)
    if "error" not in saved:
        service.agent(ns, "brief", tools=["short.*"])
        (leak,) = use(service, ns, ("short__leak", {}), agent="brief")
        assert "pin4711" not in json.dumps(leak)


def test_an_agent_has_only_the_tools_of_its_list(service, site, ns):
    service.agent(ns, "narrow", tools=["shop.find", "shop.nothing"])
    first = len(site.got)
    ok, *refused = use(
        service,
        ns,
        ("shop__find", {"id": "a"}),
        ("shop__remove", {"id": "a"}),
        ("shop.remove", {"id": "a"}),
        ("web_search", {"query": "x"}),
        ("issues_list", {}),
        ("nope", {}),
        agent="narrow",
    )
    assert ok["status"] == 200 and len(site.got) == first + 1
    for r in refused:
        assert "is not available to you in this run" in r["error"], r


def test_a_run_may_call_only_so_many_tools(service, site, ns):
    service.call("PUT", f"/namespaces/{ns}/sandboxes/few", {"max_tool_calls": 2})
    first, steps = len(site.got), "\n".join(["TOOL: shop__text", "TOOL: nope", "TOOL: shop__text"])
    g = service.ended(ns, service.group(ns, [task("work", steps, sandbox="few")]))
    one, _, over = (json.loads(x) for x in g["tasks"][0]["output"].splitlines())
    assert (
        one["status"] == 200 and over["limit_reached"] and len(site.got) == first + 1
    )  # a wrong name counts too
