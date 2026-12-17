"""Agent chats (R82): the agent chat page's saved chats (`/agent/<number>`, R85). Off when NON_AGENTIC=TRUE.

A chat is private to the person who started it: anyone else (workspace admins too) gets 404 for it. Its runs follow
the run rules (agent_runs.py): a chat about an issue is visible there to people who can read the issue. Chats are
personal data, like saved views: they are committed directly (no workspace activity row or event, nothing for
context-svc) and changes go out on the person's own realtime channel only (`{type: "agent_chat", action, id,
data}`), so a second tab can update its list. Turns are sent with `POST /chat` (agentic.py, chat_turn.py).
"""

import asyncio
import hashlib
import json
import logging
import mimetypes
import uuid

from fastapi import APIRouter, Depends, HTTPException, Path, UploadFile
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import (
    AgentChat,
    AgentChatAttachment,
    AgentChatMessage,
    Issue,
    Project,
    Task,
    Team,
    WorkspaceMember,
)
from ..schemas import (
    AgentChatDetailOut,
    AgentChatMessageOut,
    AgentChatOut,
    AgentChatPatch,
    ChatAttachmentOut,
    ChatAttachmentRef,
    ChatIssueRef,
    ChatPinsIn,
    ChatProjectRef,
    ChatScope,
)
from ..utils.errors import not_found
from ..utils.flags import agentic_enabled
from ..utils.redis import redis
from ..utils.storage import storage
from . import agents
from .files import MAX_UPLOAD, clean_path
lazy from . import chat_turn

router = APIRouter(prefix="/api/v1/agentic", tags=["agent-chats"], dependencies=[Depends(agentic_enabled)])
log = logging.getLogger("agent_chats")
TITLE_LEN = 60
DONE = ("succeeded", "failed", "canceled")


def title_from(message: str) -> str:
    """The first message, on one line, cut to about 60 characters at a word."""
    text = " ".join(message.split())
    if len(text) <= TITLE_LEN:
        return text or "New chat"
    head = text[: TITLE_LEN + 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else ""
    if len(cut) < TITLE_LEN // 2:  # a very long word: cut inside it
        cut = text[:TITLE_LEN]
    return cut.rstrip(" ,.;:-") + "…"


async def owned(db: AsyncSession, p: Principal, chat_id: uuid.UUID, lock: bool = False) -> AgentChat:
    """The caller's own chat in their active workspace, else 404 (never 403: a chat's existence is private)."""
    ws = await agents.in_workspace(db, p, "agent.use")
    chat = await db.get(AgentChat, chat_id, with_for_update=lock)
    if chat is None or chat.workspace_id != ws or chat.user_id != p.user_id:
        raise not_found("chat")
    return chat


async def new_chat(db: AsyncSession, p: Principal, ws: uuid.UUID, title: str, agent_key: str) -> AgentChat:
    """A chat with the person's next number in this workspace. Their membership row is locked until the commit,
    so two chats started at once never share a number."""
    await db.scalar(select(WorkspaceMember.id).where(
        WorkspaceMember.workspace_id == ws, WorkspaceMember.user_id == p.user_id).with_for_update())  # fmt: skip
    top = await db.scalar(select(func.max(AgentChat.number)).where(
        AgentChat.workspace_id == ws, AgentChat.user_id == p.user_id))  # fmt: skip
    chat = AgentChat(id=uuid.uuid7(), workspace_id=ws, user_id=p.user_id, number=(top or 0) + 1, title=title,
                     agent_key=agent_key, scope={}, skills=[], approval="ask")  # fmt: skip
    db.add(chat)
    await db.flush()  # before its first message
    return chat


class _Seen:
    """Per request: may the caller still read this issue / project? (A chat keeps its links; what it shows follows
    Cedar now, so someone who lost access does not see the title.)"""

    def __init__(self, db: AsyncSession, p: Principal) -> None:
        self.db, self.p, self.cache = db, p, {}

    async def issue(self, issue_id: uuid.UUID) -> Issue | None:
        if issue_id not in self.cache:
            i = await self.db.get(Issue, issue_id)
            t = await self.db.get(Team, i.team_id) if i else None
            ok = bool(i and await authz.allowed(self.db, self.p, "issue.read", authz.issue(i, t)))
            self.cache[issue_id] = i if ok else None
        return self.cache[issue_id]

    async def project(self, project_id: uuid.UUID) -> Project | None:
        if project_id not in self.cache:
            pr = await self.db.get(Project, project_id)
            t = await self.db.get(Team, pr.team_id) if pr else None
            ok = bool(pr and await authz.allowed(self.db, self.p, "project.read", authz.project(pr, t)))
            self.cache[project_id] = pr if ok else None
        return self.cache[project_id]


async def out(db: AsyncSession, p: Principal, c: AgentChat, seen: _Seen | None = None) -> AgentChatOut:
    seen = seen or _Seen(db, p)
    i = await seen.issue(c.issue_id) if c.issue_id else None
    task = await db.get(Task, c.task_id) if c.task_id and i else None
    scope = ChatScope.model_validate(c.scope or {})
    pid = i.project_id if i and i.project_id else scope.project_id
    pr = await seen.project(pid) if pid else None
    return AgentChatOut(
        id=c.id, number=c.number, title=c.title, agent_key=c.agent_key, pinned=c.pinned, pin_order=c.pin_order,
        issue=ChatIssueRef(identifier=i.identifier, title=i.title) if i else None,
        task=ChatIssueRef(identifier=task.identifier, title=task.title) if task else None,
        project=ChatProjectRef(id=pr.id, slug=pr.slug_id, name=pr.name) if pr else None,
        scope=scope, model=c.model, effort=c.effort, skills=list(c.skills or []), approval=c.approval,
        last_run_id=c.last_run_id, created_at=c.created_at, updated_at=c.updated_at,
    )  # fmt: skip


async def notify(
    p: Principal, action: str, chat_id: uuid.UUID | None, data: AgentChatOut | None = None
) -> None:
    """Best effort, on the person's own channel only. Actions: created, updated, deleted, pins (id null)."""
    frame = {"type": "agent_chat", "action": action, "id": str(chat_id) if chat_id else None,
             "data": data.model_dump(mode="json") if data else None}  # fmt: skip
    try:
        await redis().publish(events.user_channel(p.user_id), json.dumps(frame))
    except Exception as e:  # noqa: BLE001
        log.warning("agent_chat publish failed: %s", e)


async def _fill_pending(db: AsyncSession, msgs: list[AgentChatMessage]) -> None:
    """Replies whose stream was cut off before the run ended: take the text from the finished run."""
    changed = False
    for m in msgs:
        if m.role != "agent" or m.text or m.run_id is None:
            continue
        try:
            run = await agents.oce("runs.get", {"run_id": str(m.run_id)})
        except Exception:  # noqa: BLE001  (oce-svc down: show it as pending, try again next time)
            continue
        if run.get("status") == "succeeded":
            m.text, changed = run.get("output") or "", True
        elif run.get("status") in DONE:
            m.role, m.text, changed = "error", run.get("error") or run["status"], True
    if changed:
        await db.commit()


async def detail(db: AsyncSession, p: Principal, c: AgentChat) -> AgentChatDetailOut:
    msgs = list((await db.execute(select(AgentChatMessage).where(AgentChatMessage.chat_id == c.id)
                                  .order_by(AgentChatMessage.created_at, AgentChatMessage.id))).scalars())  # fmt: skip
    await _fill_pending(db, msgs)
    files: dict[uuid.UUID, list[ChatAttachmentRef]] = {}
    rows = await db.execute(select(AgentChatAttachment).where(AgentChatAttachment.chat_id == c.id,
                                                              AgentChatAttachment.message_id.is_not(None)))  # fmt: skip
    for a in rows.scalars():
        files.setdefault(a.message_id, []).append(ChatAttachmentRef(id=a.id, name=a.filename))
    messages = [AgentChatMessageOut(id=m.id, role=m.role, text=m.text, run_id=m.run_id,
                                    attachments=files.get(m.id, []), created_at=m.created_at) for m in msgs]  # fmt: skip
    return AgentChatDetailOut(**(await out(db, p, c)).model_dump(), messages=messages)


@router.get("/agent-chats")
async def list_agent_chats(
    limit: int = 100, offset: int = 0, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[AgentChatOut]:
    """The caller's chats: pinned first in `pin_order`, then the most recently active."""
    ws = await agents.in_workspace(db, p, "agent.use")
    q = (select(AgentChat).where(AgentChat.workspace_id == ws, AgentChat.user_id == p.user_id)
         .order_by(AgentChat.pinned.desc(), AgentChat.pin_order.asc().nulls_last(), AgentChat.updated_at.desc(),
                   AgentChat.id.desc())
         .limit(min(max(limit, 1), 200)).offset(max(offset, 0)))  # fmt: skip
    seen = _Seen(db, p)
    return [await out(db, p, c, seen) for c in (await db.execute(q)).scalars()]


@router.get("/agent-chats/by-number/{number}")
async def get_agent_chat_by_number(
    number: int = Path(ge=1), p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentChatDetailOut:
    """The chat behind `/agent/<number>` (R79), with its messages."""
    ws = await agents.in_workspace(db, p, "agent.use")
    c = await db.scalar(select(AgentChat).where(AgentChat.workspace_id == ws, AgentChat.user_id == p.user_id,
                                                AgentChat.number == number))  # fmt: skip
    if c is None:
        raise not_found("chat")
    return await detail(db, p, c)


@router.get("/agent-chats/{chat_id}")
async def get_agent_chat(
    chat_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> AgentChatDetailOut:
    """The chat with its messages, oldest first."""
    return await detail(db, p, await owned(db, p, chat_id))


@router.patch("/agent-chats/{chat_id}")
async def update_agent_chat(
    chat_id: uuid.UUID,
    body: AgentChatPatch,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> AgentChatOut:
    """Rename, pin or unpin, or change the chat's settings (checked like on `POST /chat`)."""
    c = await owned(db, p, chat_id, lock=True)
    sent = body.model_fields_set
    if "title" in sent and body.title is not None:
        c.title, c.title_set = body.title.strip() or c.title, True
    if "pinned" in sent and body.pinned is not None and body.pinned != c.pinned:
        c.pinned = body.pinned
        c.pin_order = (await _last_pin(db, c) + 1) if body.pinned else None
    await chat_turn.apply_settings(db, p, c, body, sent)
    await db.flush()
    await db.commit()
    await db.refresh(c)
    res = await out(db, p, c)
    await notify(p, "updated", c.id, res)
    return res


async def _last_pin(db: AsyncSession, c: AgentChat) -> int:
    top = await db.scalar(select(func.max(AgentChat.pin_order)).where(
        AgentChat.workspace_id == c.workspace_id, AgentChat.user_id == c.user_id, AgentChat.pinned.is_(True)))  # fmt: skip
    return top or 0


@router.put("/agent-chats/pins")
async def set_agent_chat_pins(
    body: ChatPinsIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[AgentChatOut]:
    """The full pin order after a drag and drop. Returns the pinned chats in order."""
    ws = await agents.in_workspace(db, p, "agent.use")
    ids = list(dict.fromkeys(body.ids))
    mine = AgentChat.workspace_id == ws, AgentChat.user_id == p.user_id
    found = set((await db.execute(select(AgentChat.id).where(*mine, AgentChat.id.in_(ids)))).scalars())
    if missing := [str(x) for x in ids if x not in found]:
        raise not_found(f"chat {missing[0]}")
    await db.execute(update(AgentChat).where(*mine, AgentChat.id.not_in(ids), AgentChat.pinned.is_(True))
                     .values(pinned=False, pin_order=None))  # fmt: skip
    for n, cid in enumerate(ids, start=1):
        await db.execute(update(AgentChat).where(AgentChat.id == cid).values(pinned=True, pin_order=n))
    await db.commit()
    rows = await db.execute(
        select(AgentChat).where(*mine, AgentChat.pinned.is_(True)).order_by(AgentChat.pin_order)
    )
    seen = _Seen(db, p)
    res = [await out(db, p, c, seen) for c in rows.scalars()]
    await notify(p, "pins", None)
    return res


@router.delete("/agent-chats/{chat_id}", status_code=204)
async def delete_agent_chat(
    chat_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    """Deletes the chat, its messages and its attachment rows. Its runs stay in the run history."""
    c = await owned(db, p, chat_id)
    await db.execute(delete(AgentChat).where(AgentChat.id == c.id))
    await db.commit()
    await notify(p, "deleted", chat_id)


@router.post("/chat-attachments", status_code=201)
async def upload_chat_attachment(
    file: UploadFile, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> ChatAttachmentOut:
    """A file for the next chat message; send its id in `POST /chat` `attachment_ids`. Works before the chat
    exists. Same storage and size limit (20 MB) as issue attachments; private to the uploader."""
    ws = await agents.in_workspace(db, p, "agent.use")
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(413, f"file too large (max {MAX_UPLOAD // (1024 * 1024)} MB)")
    name, _ = clean_path(None, file.filename)
    sha = hashlib.sha256(data).hexdigest()
    ctype = file.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    if ctype == "application/octet-stream":
        ctype = mimetypes.guess_type(name)[0] or ctype
    key = f"{ws}/blobs/{sha}"
    await asyncio.to_thread(storage().put_if_absent, key, data, ctype)
    a = AgentChatAttachment(id=uuid.uuid7(), workspace_id=ws, user_id=p.user_id, filename=name, content_type=ctype,
                            size=len(data), sha256=sha, object_key=key)  # fmt: skip
    db.add(a)
    await db.commit()
    return ChatAttachmentOut(id=a.id, name=a.filename, size=a.size, content_type=a.content_type)
