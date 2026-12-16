import asyncio
import io
import uuid

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import access
from ..auth import roles as R
from ..auth.deps import Principal, current_principal, require
from ..db import get_db
from ..models import Attachment, View
from ..schemas import AttachmentOut, IssueFilter, IssueOut, ViewIn, ViewOut
from ..storage import storage
from .issues import search_issues

router = APIRouter(prefix="/api/v1")


# ---------- views (saved filters, like Linear custom views) ----------
@router.get("/workspaces/{ws_id}/views", tags=["views"])
async def list_views(ws_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[ViewOut]:
    await access.workspace(db, p, ws_id)
    q = select(View).where(View.workspace_id == ws_id, or_(View.shared.is_(True), View.owner_id == p.user.id)).order_by(View.name)
    return [ViewOut.model_validate(v) for v in (await db.execute(q)).scalars()]


@router.post("/workspaces/{ws_id}/views", tags=["views"], status_code=201)
async def create_view(ws_id: uuid.UUID, body: ViewIn, p: Principal = Depends(require(R.READ)), db: AsyncSession = Depends(get_db)) -> ViewOut:
    await access.workspace(db, p, ws_id)
    v = View(workspace_id=ws_id, owner_id=p.user.id, **body.model_dump(exclude={"filters"}), filters=body.filters.model_dump(mode="json"))
    db.add(v)
    await db.commit()
    return ViewOut.model_validate(v)


async def _view(db: AsyncSession, p: Principal, view_id: uuid.UUID) -> View:
    v = await db.get(View, view_id)
    if not v:
        raise HTTPException(404, "view not found")
    await access.workspace(db, p, v.workspace_id)
    if not v.shared and v.owner_id != p.user.id:
        raise HTTPException(404, "view not found")
    return v


@router.put("/views/{view_id}", tags=["views"])
async def update_view(view_id: uuid.UUID, body: ViewIn, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> ViewOut:
    v = await _view(db, p, view_id)
    if v.owner_id != p.user.id and not p.can(R.MEMBERS_MANAGE):
        raise HTTPException(403, "only the owner can edit this view")
    for k, val in body.model_dump(exclude={"filters"}).items():
        setattr(v, k, val)
    v.filters = body.filters.model_dump(mode="json")
    await db.commit()
    return ViewOut.model_validate(v)


@router.delete("/views/{view_id}", tags=["views"], status_code=204)
async def delete_view(view_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> None:
    v = await _view(db, p, view_id)
    if v.owner_id != p.user.id and not p.can(R.MEMBERS_MANAGE):
        raise HTTPException(403, "only the owner can delete this view")
    await db.delete(v)
    await db.commit()


@router.get("/views/{view_id}/issues", tags=["views"])
async def view_issues(view_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[IssueOut]:
    v = await _view(db, p, view_id)
    f = IssueFilter.model_validate(v.filters or {})
    f.team_id = f.team_id or v.team_id
    f.project_id = f.project_id or v.project_id
    return await search_issues(db, p, v.workspace_id, f, v.order_by)


# ---------- attachments (MinIO) ----------
MAX_UPLOAD = 20 * 1024 * 1024


@router.get("/issues/{issue_id}/attachments", tags=["attachments"])
async def list_attachments(issue_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[AttachmentOut]:
    await access.issue(db, p, issue_id)
    rows = (await db.execute(select(Attachment).where(Attachment.issue_id == issue_id).order_by(Attachment.created_at))).scalars()
    return [AttachmentOut.model_validate(a) for a in rows]


@router.post("/issues/{issue_id}/attachments", tags=["attachments"], status_code=201)
async def upload(issue_id: uuid.UUID, file: UploadFile, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> AttachmentOut:
    i, t = await access.issue(db, p, issue_id)
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (max 20 MB)")
    aid = uuid.uuid7()
    key = f"{t.workspace_id}/{i.id}/{aid}"
    ctype = file.content_type or "application/octet-stream"
    await asyncio.to_thread(storage().put_object, key, io.BytesIO(data), len(data), ctype)
    a = Attachment(id=aid, issue_id=i.id, uploader_id=p.user.id, filename=file.filename or "file", content_type=ctype, size=len(data), object_key=key)
    db.add(a)
    await db.commit()
    return AttachmentOut.model_validate(a)


@router.get("/attachments/{attachment_id}", tags=["attachments"])
async def download(attachment_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)):
    a = await db.get(Attachment, attachment_id)
    if not a:
        raise HTTPException(404, "attachment not found")
    await access.issue(db, p, a.issue_id)
    data = await asyncio.to_thread(storage().get_object, a.object_key)
    safe = a.filename.replace('"', "")
    return StreamingResponse(io.BytesIO(data), media_type=a.content_type, headers={"Content-Disposition": f'attachment; filename="{safe}"'})
