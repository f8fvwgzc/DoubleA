"""work-svc: the single API for the UI (modular monolith).

REST + OpenAPI under /api/v1 (what the UI uses). JSON-RPC 2.0 at /rpc for other services
(cluster-internal only; the ingress does not route /rpc).
"""
import asyncio
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import func, select

from doublea_common.jsonrpc import JsonRpcServer, RpcError

from .auth.providers import enabled_providers, hasher
from .clients import edge, graph_sync, node
from .config import settings
from .db import SessionLocal, init_db
from .models import ESTIMATE_SCALES, Comment, Issue, Project, Role, Status, Team, User, Workspace, WorkspaceMember
from .routers import agentic, auth, issues, teams_projects, views_files, workspaces
from .schemas import AppConfig
from .storage import storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("work-svc")

PRIORITIES = {0: "No priority", 1: "Urgent", 2: "High", 3: "Medium", 4: "Low"}


async def seed() -> None:
    """First start: admin user (platform_admin + workspace_owner) and a starter workspace."""
    s = settings()
    if not s.admin_email or not s.admin_password:
        log.warning("ADMIN_EMAIL/ADMIN_PASSWORD not set; skipping seed")
        return
    async with SessionLocal() as db:
        if (await db.execute(select(func.count()).select_from(User))).scalar_one():
            return
        admin = User(email=s.admin_email.lower(), name="Admin", password_hash=hasher.hash(s.admin_password), is_platform_admin=True)
        db.add(admin)
        await db.flush()
        ws = Workspace(name="DoubleA", slug="doublea", owner_id=admin.id)
        db.add(ws)
        await db.flush()
        db.add(WorkspaceMember(workspace_id=ws.id, user_id=admin.id, role=Role.workspace_owner))
        team = Team(workspace_id=ws.id, name="Engineering", key="ENG")
        db.add(team)
        await db.flush()
        proj = Project(team_id=team.id, name="Getting started", description="First project")
        db.add(proj)
        await db.commit()
        log.info("seeded admin %s and workspace 'doublea'", admin.email)
        graph_sync(
            [node("User", admin.id, name=admin.name), node("Workspace", ws.id, name=ws.name), node("Team", team.id, name=team.name, key=team.key), node("Project", proj.id, name=proj.name)],
            [edge("User", admin.id, "OWNS", "Workspace", ws.id), edge("Team", team.id, "IN_WORKSPACE", "Workspace", ws.id), edge("Project", proj.id, "OWNED_BY_TEAM", "Team", team.id)],
        )


@asynccontextmanager
async def lifespan(_: FastAPI):
    for attempt in range(30):
        try:
            await init_db()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("db not ready (%s), retry %d", e, attempt)
            await asyncio.sleep(2)
    await seed()
    try:
        await asyncio.to_thread(storage().ensure_bucket)
    except Exception as e:  # noqa: BLE001
        log.warning("minio bucket check failed: %s", e)
    log.info("work-svc ready (NON_AGENTIC=%s)", settings().non_agentic)
    yield


app = FastAPI(title="DoubleA work-svc", version="0.1.0", lifespan=lifespan)
for r in (auth, workspaces, teams_projects, issues, views_files, agentic):
    app.include_router(r.router)


@app.get("/healthz", tags=["system"])
async def healthz() -> dict:
    return {"ok": True}


@app.get("/api/v1/config", tags=["system"])
async def app_config() -> AppConfig:
    """Public. The UI reads `non_agentic` here to hide or show every agentic button and the chat sidebar."""
    return AppConfig(
        non_agentic=settings().non_agentic,
        auth_providers=enabled_providers(),
        statuses=[s.value for s in Status],
        priorities=PRIORITIES,
        estimate_scales={k.value: v for k, v in ESTIMATE_SCALES.items()},
    )


# ---------- JSON-RPC for other services (internal) ----------
rpc = JsonRpcServer()


@rpc.method("system.config")
async def rpc_config() -> dict:
    return {"non_agentic": settings().non_agentic}


@rpc.method("issues.get")
async def rpc_issue(issue_id: str) -> dict:
    async with SessionLocal() as db:
        i = await db.get(Issue, uuid.UUID(issue_id))
        if not i:
            raise RpcError(-32004, "issue not found")
        return {"id": str(i.id), "identifier": i.identifier, "title": i.title, "description": i.description, "status": i.status.value, "priority": i.priority, "estimate": i.estimate}


@rpc.method("issues.add_agent_comment")
async def rpc_comment(issue_id: str, agent_key: str, body: str) -> dict:
    if settings().non_agentic:
        raise RpcError(-32003, "NON_AGENTIC=TRUE")
    async with SessionLocal() as db:
        if not await db.get(Issue, uuid.UUID(issue_id)):
            raise RpcError(-32004, "issue not found")
        c = Comment(issue_id=uuid.UUID(issue_id), agent_key=agent_key, body=body)
        db.add(c)
        await db.commit()
        return {"id": str(c.id)}


app.include_router(rpc.router)
