"""One agent chat turn (R82): checks a `POST /chat` request, saves the chat and the person's message, and records
the agent's reply when its run ends. agentic.py owns the route and its SSE frames; agent_chats.py the chat rows.

Checks (each one Cedar or the admin's choice, never wider):
- model / effort: among the models the admin enabled (R59), 422 otherwise.
- skills: keys of the oce-svc skill registry, 422 otherwise.
- scope {team_id, project_id, iteration_id} and issue / task: the caller must be able to read each (else 404); they
  must fit together (a project or iteration of that team, a task of that issue; else 422).
- approval "auto": the run may approve its own tool calls, but its tools are still the ones Cedar allows the agent
  and every call is checked by Cedar again in work-svc (agent_rpc.py). "ask": oce-svc waits for a person.
- attachments: uploaded by the caller in this workspace and not sent yet.
- agent: the key sent, else (a new chat, or the old `conversation_id` path) the workspace's first agent that can
  chat (agent_pick.py, R89; 409 when there is none). An existing chat keeps its saved agent.
"""

import asyncio
import logging
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import SessionLocal
from ..middleware import authz
from ..middleware.principal import Principal
from ..models import AgentChat, AgentChatAttachment, AgentChatMessage, Issue, Iteration, Project, Task, Team
from ..schemas import ChatIn, ChatRef, ChatScope
from ..utils.errors import conflict, invalid, not_found
from ..utils.storage import storage
from . import agent_chats, agent_models, agent_pick, agents
from .agent_runs import RunIn

log = logging.getLogger("chat_turn")
NEW_FIELDS = {"chat_id", "task_id", "model", "effort", "skills", "approval", "scope", "attachment_ids"}
TEXT_TYPES = ("text/", "application/json", "application/xml", "application/yaml", "application/x-yaml",
              "application/javascript", "application/x-sh", "application/sql", "application/csv")  # fmt: skip
TEXT_MAX, TEXT_TOTAL = 60_000, 120_000  # characters of attachment text the agent reads (per file, per turn)


@dataclass
class Turn:
    run_in: RunIn
    extra: dict  # more run input: approval, skills, scope, task, attachments
    p: Principal
    chat: AgentChat | None = None
    new: bool = False
    reply_id: uuid.UUID | None = None

    def ref(self) -> ChatRef | None:
        c = self.chat
        return ChatRef(id=c.id, number=c.number, title=c.title) if c else None

    async def started(self, db: AsyncSession, run_id: str) -> None:
        """The run exists: add the (empty) reply that the run fills, commit, tell the person's other tabs."""
        if self.chat is None:
            return
        rid = uuid.UUID(run_id)
        reply = AgentChatMessage(id=uuid.uuid7(), chat_id=self.chat.id, role="agent", text="", run_id=rid)
        db.add(reply)
        self.reply_id, self.chat.last_run_id = reply.id, rid
        await db.flush()
        await db.commit()
        await db.refresh(self.chat)
        data = await agent_chats.out(db, self.p, self.chat)
        await agent_chats.notify(self.p, "created" if self.new else "updated", self.chat.id, data)

    async def finish(self, ok: bool, text: str) -> None:
        """The run ended while the stream was open: store the reply (else GET fills it from the run later)."""
        if self.reply_id is None:
            return
        try:
            async with SessionLocal() as db:
                m = await db.get(AgentChatMessage, self.reply_id)
                if m is None:  # the chat was deleted meanwhile
                    return
                if not m.text:
                    m.role, m.text = ("agent" if ok else "error"), text
                c = await db.get(AgentChat, m.chat_id)
                c.updated_at = func.now()
                await db.commit()
                await db.refresh(c)
                await agent_chats.notify(self.p, "updated", c.id, await agent_chats.out(db, self.p, c))
        except Exception as e:  # noqa: BLE001  (the stream must still end cleanly; GET fills the reply)
            log.warning("saving the reply of chat %s failed: %s", self.chat.id if self.chat else None, e)


async def prepare(db: AsyncSession, p: Principal, body: ChatIn) -> Turn:
    """Checks, then the chat (created when `chat_id` is missing) and the person's message: flushed, not committed,
    so a refused run (start_run raises) saves nothing."""
    sent = body.model_fields_set
    if body.chat_id is None and body.conversation_id:  # the old chat sidebar: unsaved, as before
        if extra := sorted((sent & NEW_FIELDS) - {"chat_id"}):
            raise invalid(
                f"conversation_id (the old unsaved chat) cannot take {', '.join(extra)}: send chat_id, or neither"
            )
        key = body.agent_key
        if not key:  # R89: no agent is assumed
            key = await agent_pick.pick(db, await agents.in_workspace(db, p, "agent.use"), "chat")
        run_in = RunIn(agent_key=key, kind="chat", message=body.message, issue_id=body.issue_id,
                       conversation=f"{p.user_id}:{body.conversation_id}")  # fmt: skip
        return Turn(run_in=run_in, extra={}, p=p)
    ws = await agents.in_workspace(db, p, "agent.use")
    chat = await agent_chats.owned(db, p, body.chat_id, lock=True) if body.chat_id else None
    new = chat is None
    if chat is None:
        key = await agent_pick.pick(db, ws, "chat", body.agent_key)
        chat = await agent_chats.new_chat(db, p, ws, agent_chats.title_from(body.message), key)
        sent = sent | {"agent_key"}  # a key that was sent is checked below (404 for a wrong one)
    elif not body.agent_key and not await agent_pick.usable(db, ws, chat.agent_key):
        chat.agent_key = await agent_pick.pick(db, ws, "chat")  # its agent was disabled or removed (R89)
    await apply_settings(db, p, chat, body, sent)
    await work_item(db, p, chat, body, sent)
    files = await attachments(db, p, chat, body.attachment_ids)
    msg = AgentChatMessage(id=uuid.uuid7(), chat_id=chat.id, role="user", text=body.message)
    chat.updated_at = func.now()
    db.add(msg)
    await db.flush()  # chat, then message, then the files that point at it (no ORM relationships to order them)
    for a in files:
        a.chat_id, a.message_id = chat.id, msg.id
    await db.flush()
    extra = {"approval": chat.approval, "skills": list(chat.skills or []), "scope": await scope_input(db, chat.scope),
             "task": await task_input(db, chat.task_id), "attachments": await attachment_input(files)}  # fmt: skip
    run_in = RunIn(agent_key=chat.agent_key, kind="chat", message=body.message, issue_id=chat.issue_id,
                   task_id=chat.task_id, conversation=f"{p.user_id}:chat:{chat.id}", model=chat.model,
                   effort=chat.effort)  # fmt: skip
    return Turn(run_in=run_in, extra={k: v for k, v in extra.items() if v}, p=p, chat=chat, new=new)


async def apply_settings(db: AsyncSession, p: Principal, c: AgentChat, body, sent: set[str]) -> None:
    """Agent, model, effort, skills, approval, scope: checked, then saved on the chat (PATCH and POST /chat)."""
    if "agent_key" in sent and body.agent_key:
        await agents.find(db, c.workspace_id, body.agent_key)  # 404 unless an agent of this workspace
        c.agent_key = body.agent_key
    if sent & {"model", "effort"}:
        conf = await agent_models.openai_conf(db, c.workspace_id)
        model = body.model if "model" in sent else c.model
        effort = body.effort if "effort" in sent else c.effort
        if "effort" not in sent and effort and not _offers(conf, model, effort):
            effort = None  # a new model without the old effort: its default
        agent_models.check_model(conf, model, effort)
        c.model, c.effort = model, effort
    if "skills" in sent and body.skills is not None:
        c.skills = await check_skills(body.skills)
    if "approval" in sent and body.approval:
        c.approval = body.approval
    if "scope" in sent:
        c.scope = await check_scope(db, p, c.workspace_id, body.scope)


def _offers(conf: dict, model: str | None, effort: str) -> bool:
    m = next((m for m in conf.get("models") or [] if m["id"] == (model or conf.get("default_model"))), None)
    return bool(m and effort in (m.get("efforts") or []))


async def check_skills(keys: list[str]) -> list[str]:
    keys = list(dict.fromkeys(k.strip() for k in keys if k.strip()))
    if not keys:
        return []
    known = {s["key"] for s in await agents.oce("skills.list", {})}
    if unknown := [k for k in keys if k not in known]:
        raise invalid(f"unknown skill '{unknown[0]}': pick skills from the registry")
    return keys


async def _team(db: AsyncSession, p: Principal, ws: uuid.UUID, team_id: uuid.UUID, what: str) -> Team:
    t = await db.get(Team, team_id)
    if t is None or t.workspace_id != ws or not await authz.allowed(db, p, "team.read", authz.team(t)):
        raise not_found(what)
    return t


async def check_scope(db: AsyncSession, p: Principal, ws: uuid.UUID, scope: ChatScope | None) -> dict:
    """{team_id?, project_id?, iteration_id?} as strings; the team is filled in from the project or iteration."""
    if scope is None:
        return {}
    team = await _team(db, p, ws, scope.team_id, "team") if scope.team_id else None
    out: dict[str, str] = {}
    if scope.project_id:
        pr = await db.get(Project, scope.project_id)
        t = await db.get(Team, pr.team_id) if pr else None
        if (
            not pr
            or t.workspace_id != ws
            or not await authz.allowed(db, p, "project.read", authz.project(pr, t))
        ):
            raise not_found("project")
        if team and pr.team_id != team.id:
            raise invalid("the project is not in that team")
        team, out["project_id"] = team or t, str(pr.id)
    if scope.iteration_id:
        it = await db.get(Iteration, scope.iteration_id)
        if it is None:
            raise not_found("iteration")
        t = await _team(db, p, ws, it.team_id, "iteration")
        if team and it.team_id != team.id:
            raise invalid("the iteration is not in that team")
        team, out["iteration_id"] = team or t, str(it.id)
    if team:
        out["team_id"] = str(team.id)
    return out


async def work_item(db: AsyncSession, p: Principal, c: AgentChat, body: ChatIn, sent: set[str]) -> None:
    """The issue / task the chat is about (kept from earlier turns unless sent). 404 unless readable."""
    if not sent & {"issue_id", "task_id"}:
        return
    issue_id = body.issue_id if "issue_id" in sent else c.issue_id
    task_id = body.task_id if "task_id" in sent else c.task_id
    if task_id:
        task = await db.get(Task, task_id)
        if task is None:
            raise not_found("task")
        if issue_id and task.issue_id != issue_id:
            raise invalid("the task is not on that issue")
        issue_id = task.issue_id
    if issue_id:
        i = await db.get(Issue, issue_id)
        t = await db.get(Team, i.team_id) if i else None
        if (
            not i
            or t.workspace_id != c.workspace_id
            or not await authz.allowed(db, p, "issue.read", authz.issue(i, t))
        ):
            raise not_found("task" if task_id else "issue")
    c.issue_id, c.task_id = issue_id, task_id


async def attachments(
    db: AsyncSession, p: Principal, c: AgentChat, ids: list[uuid.UUID]
) -> list[AgentChatAttachment]:
    if not ids:
        return []
    q = select(AgentChatAttachment).where(AgentChatAttachment.id.in_(ids))
    rows = {a.id: a for a in (await db.execute(q)).scalars()}
    out = []
    for aid in dict.fromkeys(ids):
        a = rows.get(aid)
        if (
            a is None
            or a.workspace_id != c.workspace_id
            or a.user_id != p.user_id
            or a.chat_id not in (None, c.id)
        ):
            raise not_found(f"attachment {aid}")
        if a.message_id is not None:
            raise conflict(f"attachment {aid} was already sent")
        out.append(a)
    return out


async def attachment_input(files: list[AgentChatAttachment]) -> list[dict]:
    """What the agent gets: name, type, size, and the text of text files (capped). Other files: the name only."""
    budget, out = TEXT_TOTAL, []
    for a in files:
        item: dict = {"name": a.filename, "content_type": a.content_type, "size": a.size}
        if budget > 0 and a.content_type.startswith(TEXT_TYPES):
            try:
                data = await asyncio.to_thread(storage().get_object, a.object_key)
                text = data[: TEXT_MAX * 4].decode("utf-8", errors="replace")[: min(TEXT_MAX, budget)]
                item["text"], budget = text, budget - len(text)
            except Exception as e:  # noqa: BLE001
                log.warning("reading chat attachment %s failed: %s", a.id, e)
                item["note"] = "the file could not be read"
        out.append(item)
    return out


async def scope_input(db: AsyncSession, scope: dict | None) -> dict | None:
    """The scope with names, so the agent knows what "this project" means (ids for its tools)."""
    out: dict = {}
    if (tid := (scope or {}).get("team_id")) and (t := await db.get(Team, uuid.UUID(tid))):
        out["team"] = {"id": tid, "key": t.key, "name": t.name}
    if (pid := (scope or {}).get("project_id")) and (pr := await db.get(Project, uuid.UUID(pid))):
        out["project"] = {"id": pid, "name": pr.name}
    if (iid := (scope or {}).get("iteration_id")) and (it := await db.get(Iteration, uuid.UUID(iid))):
        out["iteration"] = {"id": iid, "number": it.number, "name": it.name, "starts_on": str(it.starts_on),
                            "ends_on": str(it.ends_on)}  # fmt: skip
    return out or None


async def task_input(db: AsyncSession, task_id: uuid.UUID | None) -> dict | None:
    task = await db.get(Task, task_id) if task_id else None
    if task is None:
        return None
    return {"identifier": task.identifier, "title": task.title, "description": task.description or ""}
