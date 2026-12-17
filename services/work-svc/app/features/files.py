"""Attachments (MinIO) and artifacts (agent outputs, team/project only — R13).

Uploads (R77, R78): the sha256 of the bytes identifies the content. The same file (name, place and content)
uploaded again to the same issue/task adds nothing; new uploads are stored once per workspace under
`{ws}/blobs/{sha256}` and announced with an `attachment created` event, so context-svc extracts, chunks and
embeds them (once per content). context-svc reads the bytes through `files.url` (a short presigned URL).
"""

import asyncio
import hashlib
import io
import mimetypes
import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, Form, HTTPException, Response, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
lazy from doublea_common.jsonrpc import RpcError

from .. import events
from ..db import SessionLocal, get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Artifact, Attachment, Issue, Task, Team
from ..schemas import ArtifactOut, AttachmentOut
from ..utils import access
from ..utils.errors import not_found
from ..utils.storage import storage
from .rpc import rpc

router = APIRouter(prefix="/api/v1", tags=["files"])
MAX_UPLOAD = 20 * 1024 * 1024
URL_SECONDS = 300


def clean_path(path: str | None, filename: str | None) -> tuple[str, str | None]:
    """(filename, folder path or None). A folder upload sends `a/b/c.md`; no `..`, no absolute paths."""
    if path and path.strip():
        parts = [x for x in path.replace("\\", "/").split("/") if x not in ("", ".")]
        if not parts or ".." in parts or len("/".join(parts)) > 500:
            raise HTTPException(422, "invalid path")
        return parts[-1][:300], "/".join(parts)
    name = PurePosixPath((filename or "file").replace("\\", "/")).name or "file"
    return name[:300], None


async def _store(
    db: AsyncSession,
    p: Principal,
    i: Issue,
    t: Team,
    task: Task | None,
    file: UploadFile,
    path: str | None,
    response: Response,
) -> AttachmentOut:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, "file too large (max 20 MB)")
    name, rel = clean_path(path, file.filename)
    sha = hashlib.sha256(data).hexdigest()
    task_id = task.id if task else None
    same = await db.scalar(
        select(Attachment).where(
            Attachment.issue_id == i.id, Attachment.sha256 == sha, Attachment.filename == name,
            Attachment.task_id.is_(None) if task_id is None else Attachment.task_id == task_id,
            Attachment.path.is_(None) if rel is None else Attachment.path == rel,
        ).limit(1)
    )  # fmt: skip
    if same is not None:  # same file again: only the date would differ (R78)
        response.status_code = 200
        return AttachmentOut.model_validate(same).model_copy(update={"deduplicated": True})
    ctype = file.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if ctype == "application/octet-stream":
        ctype = mimetypes.guess_type(name)[0] or ctype
    key = f"{t.workspace_id}/blobs/{sha}"
    await asyncio.to_thread(storage().put_if_absent, key, data, ctype)
    a = Attachment(
        issue_id=i.id, task_id=task_id, uploader_id=p.user_id, filename=name, path=rel, content_type=ctype,
        size=len(data), sha256=sha, object_key=key,
    )  # fmt: skip
    db.add(a)
    await db.flush()
    await db.refresh(a)
    out = AttachmentOut.model_validate(a)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="attachment", entity_id=a.id, action="created", data=out
    )
    return out


@router.get("/issues/{issue_id}/attachments")
async def list_attachments(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[AttachmentOut]:
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    q = select(Attachment).where(Attachment.issue_id == i.id).order_by(Attachment.created_at)
    return [AttachmentOut.model_validate(a) for a in (await db.execute(q)).scalars()]


@router.post("/issues/{issue_id}/attachments", status_code=201)
async def upload(
    issue_id: uuid.UUID,
    file: UploadFile,
    response: Response,
    path: str | None = Form(default=None, max_length=500),
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> AttachmentOut:
    """201 with the new attachment; 200 with `deduplicated: true` when this exact file is already here."""
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    return await _store(db, p, i, t, None, file, path, response)


@router.post("/tasks/{task_id}/attachments", status_code=201)
async def upload_to_task(
    task_id: uuid.UUID,
    file: UploadFile,
    response: Response,
    path: str | None = Form(default=None, max_length=500),
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> AttachmentOut:
    task, i, t = await access.task(db, p, task_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    return await _store(db, p, i, t, task, file, path, response)


@rpc.method("files.url")
async def files_url(workspace_id: str, attachment_id: str) -> dict:
    """For context-svc (R77): a short presigned URL to an attachment's bytes, plus what to check them against."""
    async with SessionLocal() as db:
        row = (
            await db.execute(
                select(Attachment, Team.workspace_id).join(Issue, Attachment.issue_id == Issue.id)
                .join(Team, Issue.team_id == Team.id).where(Attachment.id == uuid.UUID(attachment_id))
            )
        ).first()  # fmt: skip
    if row is None or str(row[1]) != workspace_id:
        raise RpcError(-32004, "attachment not found")
    a = row[0]
    url = await asyncio.to_thread(storage().url, a.object_key, URL_SECONDS)
    return {"url": url, "sha256": a.sha256, "size": a.size, "content_type": a.content_type,
            "filename": a.filename, "path": a.path, "expires_in": URL_SECONDS}  # fmt: skip


@router.get("/attachments/{attachment_id}")
async def download(
    attachment_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
):
    a = await db.get(Attachment, attachment_id)
    if not a:
        raise not_found("attachment")
    i, t = await access.issue(db, p, a.issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    data = await asyncio.to_thread(storage().get_object, a.object_key)
    disposition = {"Content-Disposition": f'attachment; filename="{a.filename.replace('"', "")}"'}
    return StreamingResponse(io.BytesIO(data), media_type=a.content_type, headers=disposition)


@router.delete("/attachments/{attachment_id}", status_code=204)
async def delete_attachment(
    attachment_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    """The stored object goes only when no other upload in the workspace has the same content (R78)."""
    a = await db.get(Attachment, attachment_id)
    if not a:
        raise not_found("attachment")
    i, t = await access.issue(db, p, a.issue_id)
    await authz.check(db, p, "issue.update", authz.issue(i, t))
    key = a.object_key
    await db.delete(a)
    await db.flush()
    shared = await db.scalar(select(Attachment.id).where(Attachment.object_key == key).limit(1))
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="attachment",
        entity_id=attachment_id,
        action="deleted",
        changes={"issue_id": str(a.issue_id), "task_id": a.task_id and str(a.task_id)},
    )
    if shared is None:
        await asyncio.to_thread(storage().remove, key)


@router.get("/issues/{issue_id}/artifacts", tags=["artifacts"])
async def list_artifacts(
    issue_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[ArtifactOut]:
    """Only what Cedar lets this caller read (artifact.cedar), decided in one batch call."""
    i, t = await access.issue(db, p, issue_id)
    await authz.check(db, p, "issue.read", authz.issue(i, t))
    rows = (
        await db.execute(select(Artifact).where(Artifact.issue_id == i.id).order_by(Artifact.created_at))
    ).scalars()
    return [
        ArtifactOut.model_validate(a) for a in await authz.keep(db, p, "artifact.read", rows, authz.artifact)
    ]


@router.get("/artifacts/{artifact_id}", tags=["artifacts"])
async def get_artifact(
    artifact_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> ArtifactOut:
    a = await db.get(Artifact, artifact_id)
    if not a:
        raise not_found("artifact")
    await authz.check(db, p, "artifact.read", authz.artifact(a))
    return ArtifactOut.model_validate(a)
