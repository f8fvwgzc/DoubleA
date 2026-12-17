"""Inbox: notifications, issue subscriptions, favorites. Other features call notify()/subscribe()."""

import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Favorite, Issue, Notification, issue_subscriptions
from ..schemas import FavoriteIn, FavoriteOut, NotificationOut
from ..utils.errors import not_found

router = APIRouter(prefix="/api/v1", tags=["inbox"])


# ---------- helpers used by other features ----------
async def subscribe(db: AsyncSession, issue_id: uuid.UUID, user_ids: set[uuid.UUID | None]) -> None:
    rows = [{"issue_id": issue_id, "user_id": u} for u in user_ids if u]
    if rows:
        await db.execute(insert(issue_subscriptions).values(rows).on_conflict_do_nothing())


async def subscribers(db: AsyncSession, issue_id: uuid.UUID) -> set[uuid.UUID]:
    q = select(issue_subscriptions.c.user_id).where(issue_subscriptions.c.issue_id == issue_id)
    return set((await db.execute(q)).scalars())


def notify(
    db: AsyncSession,
    p,
    i: Issue,
    ws_id: uuid.UUID,
    kind: str,
    to: set[uuid.UUID],
    title: str,
    body: str | None = None,
) -> None:
    """Queue one notification per recipient (never the actor). Sent after events.commit()."""
    for user_id in to - {p.user_id}:
        n = Notification(
            id=uuid.uuid7(),
            workspace_id=ws_id,
            user_id=user_id,
            type=kind,
            actor_user_id=p.user_id,
            issue_id=i.id,
            project_id=i.project_id,
            title=title,
            body=body,
            created_at=datetime.now(UTC),
        )
        events.queue_note(db, n)


# ---------- notifications ----------
@router.get("/workspaces/{ws_id}/notifications")
async def list_notifications(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[NotificationOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    q = (
        select(Notification)
        .where(
            Notification.workspace_id == ws_id,
            Notification.user_id == p.user_id,
            Notification.archived_at.is_(None),
        )
        .order_by(Notification.created_at.desc())
        .limit(200)
    )
    return [NotificationOut.model_validate(n) for n in (await db.execute(q)).scalars()]


async def _mine(db: AsyncSession, p: Principal, notification_id: uuid.UUID) -> Notification:
    n = await db.get(Notification, notification_id)
    if not n or n.user_id != p.user_id:
        raise not_found("notification")
    return n


@router.post("/notifications/{notification_id}/read")
async def mark_read(
    notification_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> NotificationOut:
    n = await _mine(db, p, notification_id)
    n.read_at = n.read_at or datetime.now(UTC)
    await db.commit()
    return NotificationOut.model_validate(n)


@router.post("/notifications/{notification_id}/archive", status_code=204)
async def archive(
    notification_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    n = await _mine(db, p, notification_id)
    n.archived_at = datetime.now(UTC)
    await db.commit()


@router.post("/workspaces/{ws_id}/notifications/read-all", status_code=204)
async def read_all(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    await db.execute(
        update(Notification)
        .where(
            Notification.workspace_id == ws_id,
            Notification.user_id == p.user_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    await db.commit()


# ---------- favorites ----------
@router.get("/workspaces/{ws_id}/favorites", tags=["favorites"])
async def list_favorites(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[FavoriteOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    q = (
        select(Favorite)
        .where(Favorite.workspace_id == ws_id, Favorite.user_id == p.user_id)
        .order_by(Favorite.sort_order)
    )
    return [FavoriteOut.model_validate(f) for f in (await db.execute(q)).scalars()]


@router.post("/workspaces/{ws_id}/favorites", tags=["favorites"], status_code=201)
async def add_favorite(
    ws_id: uuid.UUID, body: FavoriteIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> FavoriteOut:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    f = await db.scalar(
        select(Favorite).where(
            Favorite.user_id == p.user_id,
            Favorite.target_type == body.target_type,
            Favorite.target_id == body.target_id,
        )
    )
    if not f:
        f = Favorite(workspace_id=ws_id, user_id=p.user_id, **body.model_dump())
        db.add(f)
        await db.commit()
    return FavoriteOut.model_validate(f)


@router.delete("/favorites/{favorite_id}", tags=["favorites"], status_code=204)
async def remove_favorite(
    favorite_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    await db.execute(delete(Favorite).where(Favorite.id == favorite_id, Favorite.user_id == p.user_id))
    await db.commit()
