"""Repositories (R28): connect, sync, remove; graph report and dependencies from context-svc.

The row lives here; indexing happens in context-svc. Creating a repository (or asking for a sync)
emits an event; context-svc starts indexing when it ingests it, so a restart loses nothing.
"""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import RepoProvider, Repository, RepoStatus
from ..schemas import RepositoryCreate, RepositoryOut
from ..utils import clients
from ..utils.errors import conflict, not_found

router = APIRouter(prefix="/api/v1", tags=["repositories"])


async def _repo(db: AsyncSession, p: Principal, repo_id: uuid.UUID, action: str) -> Repository:
    r = await db.get(Repository, repo_id)
    if r is None:
        raise not_found("repository")
    await authz.check(db, p, action, authz.workspace(r.workspace_id))
    return r


async def _context(method: str, params: dict) -> dict:
    try:
        return await clients.context().call(method, params)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"context-svc unavailable: {type(e).__name__}") from e


@router.get("/workspaces/{ws_id}/repositories")
async def list_repositories(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[RepositoryOut]:
    await authz.check(db, p, "repository.read", authz.workspace(ws_id))
    rows = await db.scalars(
        select(Repository).where(Repository.workspace_id == ws_id).order_by(Repository.full_name)
    )
    return [RepositoryOut.model_validate(r) for r in rows]


@router.post("/workspaces/{ws_id}/repositories", status_code=201)
async def connect_repository(
    ws_id: uuid.UUID,
    body: RepositoryCreate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> RepositoryOut:
    await authz.check(db, p, "repository.manage", authz.workspace(ws_id))
    if body.provider == RepoProvider.local and not body.local_path:
        raise HTTPException(422, "local repositories need local_path")
    exists = select(Repository.id).where(
        Repository.workspace_id == ws_id,
        Repository.provider == body.provider,
        Repository.full_name == body.full_name,
    )
    if await db.scalar(exists):
        raise conflict("repository already connected")
    r = Repository(workspace_id=ws_id, created_by=p.user_id, status=RepoStatus.pending, **body.model_dump())
    db.add(r)
    await db.flush()
    await db.refresh(r)
    out = RepositoryOut.model_validate(r)
    await events.commit(db, p, ws_id=ws_id, entity="repository", entity_id=r.id, action="created", data=out)
    return out


@router.post("/repositories/{repo_id}/sync", status_code=202)
async def sync_repository(
    repo_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> RepositoryOut:
    r = await _repo(db, p, repo_id, "repository.manage")
    out = RepositoryOut.model_validate(r)
    await events.commit(db, p, ws_id=r.workspace_id, entity="repository", entity_id=r.id, action="updated",
                        changes={"sync_requested": True}, data=out)  # fmt: skip
    return out


@router.delete("/repositories/{repo_id}", status_code=204)
async def remove_repository(
    repo_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    r = await _repo(db, p, repo_id, "repository.manage")
    ws_id = r.workspace_id
    await db.delete(r)
    await events.commit(db, p, ws_id=ws_id, entity="repository", entity_id=repo_id, action="deleted")


@router.get("/repositories/{repo_id}/overview")
async def repository_overview(
    repo_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    """Graph report: languages, definitions, communities, god nodes, bridges, cycles, questions."""
    r = await _repo(db, p, repo_id, "repository.read")
    return await _context("repo.overview", {"workspace_id": str(r.workspace_id), "repository_id": str(r.id)})


@router.get("/repositories/{repo_id}/dependencies")
async def repository_dependencies(
    repo_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> dict:
    r = await _repo(db, p, repo_id, "repository.read")
    return await _context("code.deps", {"workspace_id": str(r.workspace_id), "repository_id": str(r.id)})
