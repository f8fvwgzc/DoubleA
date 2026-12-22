"""The control API (R91, docs/OCE-API.md): its own FastAPI app, mounted at /v1 by app/main.py, so that its error
shape and its OpenAPI document (/v1/openapi.json, /v1/docs) hold nothing of the internal /rpc and /mcp."""

from fastapi import FastAPI, HTTPException, Request

from ..config import settings
from . import agents, auth, catalog, channels, clients, errors, namespaces, oce, runs, schedules, tasks

MAX_BODY = 12 * 1024 * 1024
ABOUT = """Configure and use OpenClaw Enterprise and Codex from any service. Send your key as `x-api-key`.
The guide with every header, payload and answer: services/oce-svc/docs/OCE-API.md"""


OPEN = ("/openapi.json", "/docs")  # they describe the API, so they need no key
ALSO_200 = {  # calls with a second good answer, beside the 202 or 201 of their decorator
    "ask": "The run ended within `wait_s`, or an earlier call with this Idempotency-Key made it and it has ended",
    "create_group": "The task group that an earlier call with this Idempotency-Key made",
}


class Gate:
    """Before anything else, and before the body is read: is the API on, who calls, is the body small enough. And the
    last place for an error: one that went on from here would be logged with its raw text."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        started = False

        async def sending(msg):
            nonlocal started
            started = True
            await send(msg)

        try:
            await self.enter(scope, receive, sending)
        except Exception as e:  # noqa: BLE001
            refused = errors.convert(e)
            if started:  # the server cuts the connection, so the caller sees that the answer is not whole
                raise RuntimeError(f"an answer of /v1 broke off: {refused.code}") from None
            await errors.answer(refused)(scope, receive, send)

    async def enter(self, scope, receive, send):
        if refused := auth.api_off():
            raise refused
        request, path = Request(scope), scope["path"].removeprefix(scope.get("root_path", ""))
        if path not in OPEN:
            await auth.check_in(request)
        if "\0" in path or b"%00" in scope["query_string"]:
            raise errors.invalid("the address holds a NUL character")  # Postgres takes none
        most, size = oce.MAX_BODY if path.startswith("/occ/") else MAX_BODY, 0
        # FastAPI passes its own HTTPException on when it is raised while the body is read, and no other error
        too_large = HTTPException(413, f"the body is larger than {most // 1024 // 1024} MB")
        if int(request.headers.get("content-length") or 0) > most:
            raise too_large

        async def limited():
            nonlocal size
            msg = await receive()
            size += len(msg.get("body", b""))
            if size > most:
                raise too_large
            return msg

        await self.app(scope, limited, send)


def create() -> FastAPI:
    app = FastAPI(title="oce-svc control API", version="1.0.0", description=ABOUT, redoc_url=None,
                  responses=errors.DOCUMENTED)  # fmt: skip
    errors.install(app)
    app.add_middleware(Gate)
    for route in (*runs.router.routes, *tasks.router.routes):
        if route.name in ALSO_200:
            route.responses = {**route.responses, 200: {"model": dict, "description": ALSO_200[route.name]}}
    for part in (oce, clients, namespaces, agents, catalog, runs, tasks, channels, schedules):
        app.include_router(part.router)
    return app


def on() -> bool:
    return bool(settings().oce_admin_key)
