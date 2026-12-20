"""The installation (docs/OCE-API.md#calls-installation): health, the Console's address, OpenClaw Enterprise's own API, the
audit log, and a check of the authz-svc."""

import re
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import select, text

from ..config import settings
from ..db import Session
from ..features import authz
from ..models import AuditEvent, Space
from ..utils import audit, occ, occ_store, spaces
from ..utils.redis import redis
from . import agents, bootstrap
from .auth import Caller, In, need, within
from .errors import ApiError, invalid
from .schemas import AuthzCheckIn

router = APIRouter()
admin, read = need("admin"), need("read")
SAFE_PATH = re.compile(r"[A-Za-z0-9_.:@/-]{1,500}")
# the login of people and the one-time setup: never through a service's key
DENIED = ("api/auth", "installation/bootstrap")
MAX_BODY = 20 * 1024 * 1024


# ---- health ----
async def parts(own: bool = False) -> dict[str, Any]:
    """What oce-svc needs, each `ok` or the reason. `own`: without OpenClaw Enterprise."""

    async def postgres() -> None:
        async with Session() as db:
            await db.execute(text("select 1 from oce.spaces limit 1"))

    async def cache() -> None:
        await redis().ping()

    async def oce() -> None:
        await occ.client().get("/installation")

    out = {}
    probes = [("postgres", postgres), ("redis", cache), ("openclaw_enterprise", oce)]
    for name, probe in probes[:2] if own else probes:
        try:
            await probe()
            out[name] = "ok"
        except occ.OccError as e:
            out[name] = str(e)
        except Exception as e:  # noqa: BLE001  (the name is enough, the text can hold a password)
            out[name] = f"not available ({type(e).__name__})"
    return out


@router.get("/status", tags=["installation"], summary="Is everything there, and what is configured")
async def status(_: Caller = Depends(read)) -> dict:
    s, found = settings(), await parts()
    return {
        "ok": all(v == "ok" for v in found.values()), "parts": found, "bootstrap": await bootstrap.summary(),
        "sandbox": {"driver": s.sandbox_driver, "image": s.sandbox_image},
        "openai_configured": bool(s.openai_api_key), "authz_configured": bool(s.authz_url),
        "secrets_configured": bool(s.oce_secrets_key), "console_url": console_home(),
        "limits": {"max_tasks_per_group": s.oce_max_tasks_per_group, "max_parallel_tasks": s.oce_max_parallel_tasks,
                   "max_active_groups": s.oce_max_active_groups},
    }  # fmt: skip


def console_home() -> str | None:
    return f"{settings().console_url}/console/" if settings().console_url else None


@router.get("/console", tags=["installation"], summary="Where the OpenClaw Enterprise Console opens")
async def console(who: Caller = Depends(read)) -> dict:
    """The addresses to open in a browser. People sign in there with their own Console account."""
    home = console_home()
    if home is None:
        raise ApiError(503, "oce_unavailable", "no Console address: set OCE_CONSOLE_URL")
    async with Session() as db:
        rows = [s for s in (await db.scalars(select(Space).order_by(Space.key))).all() if who.sees(s.key)]
    items = []
    for s in rows:
        ns = await occ_store.get_ns(str(s.id))
        items.append(
            {"namespace": s.key, "url": f"{home}agents?namespace={ns['namespace_id']}" if ns else None}
        )
    return {"url": home, "namespaces": items}


# ---- OpenClaw Enterprise's own API ----
def occ_path(path: str) -> str:
    """Refuse what could reach another address than it says: the path is sent as it is."""
    clean = path.strip("/")
    if not SAFE_PATH.fullmatch(clean) or any(p in ("", ".", "..") for p in clean.split("/")):
        raise invalid("not a path of the OpenClaw Enterprise API")
    if any(clean == d or clean.startswith(d + "/") for d in DENIED):
        raise ApiError(
            403, "forbidden", f"/{clean} is for people who sign in at the Console, not for services"
        )
    return "/" + clean


async def _pass_on(path: str, request: Request, who: Caller) -> Response:
    target, body = occ_path(path), await request.body()
    if len(body) > MAX_BODY:
        raise ApiError(413, "too_large", "the body is larger than 20 MB")
    r = await occ.client().raw(request.method, target, query=request.url.query, body=body)
    if request.method != "GET":
        await audit.record(None, who.name, f"occ.{request.method.lower()}", target,
                           "ok" if r.status_code < 400 else "error", {"status": r.status_code})  # fmt: skip
    kind = r.headers.get("content-type", "application/json")
    return Response(r.content if r.status_code != 204 else None, r.status_code, media_type=kind)


def _occ_route(method: str):
    async def call(path: str, request: Request, who: Caller = Depends(admin)) -> Response:
        return await _pass_on(path, request, who)

    router.add_api_route("/occ/{path:path}", call, methods=[method], tags=["openclaw enterprise"],
                         name=f"occ_{method.lower()}", response_class=Response,
                         operation_id=f"occ_{method.lower()}",
                         summary=f"{method} on OpenClaw Enterprise's own API, with its own answer (admin)")  # fmt: skip


for _m in ("GET", "POST", "PUT", "PATCH", "DELETE"):
    _occ_route(_m)


# ---- audit ----
async def _audit(space_id: uuid.UUID | None, action: str | None, outcome: str | None, before: datetime | None,
                 limit: int) -> dict:  # fmt: skip
    q = select(AuditEvent).order_by(AuditEvent.at.desc(), AuditEvent.id.desc()).limit(limit)
    if space_id:
        q = q.where(AuditEvent.space_id == space_id)
    if action:
        q = q.where(AuditEvent.action.startswith(action, autoescape=True))
    if outcome:
        q = q.where(AuditEvent.outcome == outcome)
    if before:
        q = q.where(AuditEvent.at < before)
    async with Session() as db:
        rows = (await db.scalars(q)).all()
    return {"items": [{"at": e.at, "namespace_id": e.space_id, "actor": e.actor, "action": e.action,
                       "target": e.target, "outcome": e.outcome, "detail": e.detail} for e in rows]}  # fmt: skip


Limit = Query(default=100, ge=1, le=500)


@router.get("/audit", tags=["audit"], summary="Everything that was changed or decided (admin)")
async def audit_all(_: Caller = Depends(admin), action: str | None = None, outcome: str | None = None,
                    before: datetime | None = None, limit: int = Limit) -> dict:  # fmt: skip
    return await _audit(None, action, outcome, before, limit)


@router.get("/namespaces/{namespace}/audit", tags=["audit"], summary="The same for one namespace")
async def audit_space(at: In = Depends(within("configure")), action: str | None = None, outcome: str | None = None,
                      before: datetime | None = None, limit: int = Limit) -> dict:  # fmt: skip
    """`action` matches the beginning: `authz.` gives every answer of the authz-svc."""
    return await _audit(at.space.id, action, outcome, before, limit)


# ---- authz-svc ----
@router.post(
    "/namespaces/{namespace}/authz/check", tags=["authz"], summary="Ask the authz-svc what an agent may do"
)
async def check_authz(body: AuthzCheckIn, at: In = Depends(within("configure"))) -> dict:
    """The agent's own tool list first, then the authz-svc: the same question as in a run, plus `check: true` in the
    context. A start is asked for the client that calls. Nothing is executed."""
    a = await agents.find(at.space, body.agent)
    if body.action == "tool.call" and not spaces.tool_allowed(a.tools, body.resource):
        return {
            "decision": "deny",
            "reason": f"'{body.resource}' is not in the agent's tools",
            "source": "agent",
        }
    subject = authz.agent_subject(at.space, {"key": a.key, "name": a.name})
    client = {"type": "client", "id": at.who.name, "properties": {"user": body.context.get("user")}}
    match body.action:  # as runs.permit, authz.tool_guard and authz.codex_decision ask
        case "run.start":
            subject, resource = client, {"type": "agent", "id": body.agent}
        case "task_group.create":
            subject, resource = client, {"type": "namespace", "id": at.space.key}
        case "tool.call":
            resource = {"type": "tool", "id": body.resource}
        case _:
            resource = {"type": body.action.removeprefix("codex."), "id": body.resource}
    d = await authz.check(
        at.space, body.action, subject, resource, {**body.context, "check": True}, actor=at.who.name
    )
    return {"decision": d.decision, "reason": d.reason, "source": d.source}


# ---- bootstrap ----
@router.get("/bootstrap", tags=["installation"], summary="What the bootstrap file has applied (admin)")
async def get_bootstrap(_: Caller = Depends(admin)) -> dict:
    return await bootstrap.summary(full=True)


@router.post(
    "/bootstrap", tags=["installation"], summary="Apply the bootstrap file again, every item (admin)"
)
async def run_bootstrap(_: Caller = Depends(admin)) -> dict:
    await bootstrap.apply(force=True)
    return await bootstrap.summary(full=True)
