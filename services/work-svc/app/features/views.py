"""Saved views (Linear custom views)."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import View
from ..schemas import IssueFilter, IssueOut, ViewIn, ViewOut
from ..utils.errors import forbidden, not_found
lazy from . import issues

router = APIRouter(prefix="/api/v1", tags=["views"])


@router.get("/workspaces/{ws_id}/views")
async def list_views(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[ViewOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    q = select(View).where(View.workspace_id == ws_id, or_(View.shared.is_(True), View.owner_id == p.user_id))
    return [ViewOut.model_validate(v) for v in (await db.execute(q.order_by(View.name))).scalars()]


@router.post("/workspaces/{ws_id}/views", status_code=201)
async def create_view(
    ws_id: uuid.UUID, body: ViewIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> ViewOut:
    await authz.check(db, p, "view.create", authz.workspace(ws_id))
    v = View(workspace_id=ws_id, owner_id=p.user_id, **body.model_dump(exclude={"filters"}))
    v.filters = body.filters.model_dump(mode="json")
    db.add(v)
    await db.commit()
    return ViewOut.model_validate(v)


async def _view(db: AsyncSession, p: Principal, view_id: uuid.UUID, write: bool = False) -> View:
    v = await db.get(View, view_id)
    if not v or (not v.shared and v.owner_id != p.user_id):
        raise not_found("view")
    await authz.check(db, p, "workspace.read", authz.workspace(v.workspace_id))
    if (
        write
        and v.owner_id != p.user_id
        and not await authz.allowed(db, p, "workspace.update", authz.workspace(v.workspace_id))
    ):
        raise forbidden("only the owner can change this view")
    return v


@router.put("/views/{view_id}")
async def update_view(
    view_id: uuid.UUID, body: ViewIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> ViewOut:
    v = await _view(db, p, view_id, write=True)
    for k, val in body.model_dump(exclude={"filters"}).items():
        setattr(v, k, val)
    v.filters = body.filters.model_dump(mode="json")
    await db.commit()
    return ViewOut.model_validate(v)


@router.delete("/views/{view_id}", status_code=204)
async def delete_view(
    view_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    await db.delete(await _view(db, p, view_id, write=True))
    await db.commit()


@router.get("/views/{view_id}/issues")
async def view_issues(
    view_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[IssueOut]:
    v = await _view(db, p, view_id)
    f = IssueFilter.model_validate(v.filters or {})
    f.team_id, f.project_id = f.team_id or v.team_id, f.project_id or v.project_id
    return await issues.search(db, v.workspace_id, f, v.order_by)
