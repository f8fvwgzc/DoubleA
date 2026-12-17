"""Search (R30): context-svc ranks (full-text + graph, fused); Postgres stays canonical and Cedar decides
what this caller may see. Hits the caller cannot read are dropped before they leave."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Artifact, Attachment, Comment, Issue, Milestone, Project, Task, Team, View
from ..schemas import SearchHit, SearchOut
from ..utils import clients

router = APIRouter(prefix="/api/v1/workspaces", tags=["search"])
CODE = {"File", "Function", "Method", "Class", "Interface", "Module", "Endpoint", "Package", "Service", "Script",
        "Config", "Community", "Insight"}  # fmt: skip
KNOWLEDGE = {"Decision", "Problem", "Solution", "Learning", "Concept"}


async def _issue_ids(db: AsyncSession, hits: list[dict]) -> dict[str, uuid.UUID]:
    """Each Issue / Task / Comment hit → the issue whose access decides it."""
    want = {"Issue": [], "Task": [], "Comment": []}
    for h in hits:
        if h["kind"] in want:
            want[h["kind"]].append(uuid.UUID(h["id"]))
    out = {str(i): i for i in want["Issue"]}
    for model in (Task, Comment):
        ids = want[model.__name__]
        if ids:
            for row_id, issue_id in await db.execute(
                select(model.id, model.issue_id).where(model.id.in_(ids))
            ):
                out[str(row_id)] = issue_id
    return out


async def _attachments(db: AsyncSession, hits: list[dict]) -> dict[str, Attachment]:
    """The attachments that Document hits stand for, as Postgres has them (canonical issue ids)."""
    ids = {uuid.UUID(a["id"]) for h in hits if h["kind"] == "Document" for a in h.get("attachments") or []}
    if not ids:
        return {}
    return {str(a.id): a for a in await db.scalars(select(Attachment).where(Attachment.id.in_(ids)))}


def _documents(hits: list[dict], att: dict[str, Attachment], readable: set[uuid.UUID]) -> set[str]:
    """A Document is shown once, with only the uploads this caller may read (their issue); its title is
    rebuilt from those names, so a name from an issue the caller cannot read never shows."""
    ok = set()
    for h in hits:
        if h["kind"] != "Document":
            continue
        keep = [
            a for a in (att.get(x["id"]) for x in h.get("attachments") or []) if a and a.issue_id in readable
        ]
        h["attachments"] = [{"id": a.id, "filename": a.filename, "path": a.path, "issue_id": a.issue_id,
                             "task_id": a.task_id} for a in keep]  # fmt: skip
        names = list(dict.fromkeys(a.path or a.filename for a in keep))
        if names:
            h["title"] = names[0] + (f" (+{len(names) - 1} more names)" if len(names) > 1 else "")
            ok.add(h["id"])
    return ok


async def _allowed(db: AsyncSession, p: Principal, ws_id: uuid.UUID, hits: list[dict]) -> set[str]:
    ok: set[str] = set()
    owner = await _issue_ids(db, hits)
    att = await _attachments(db, hits)
    issues = {i.id: (i, t) for i, t in await db.execute(
        select(Issue, Team).join(Team, Issue.team_id == Team.id)
        .where(Issue.id.in_(set(owner.values()) | {a.issue_id for a in att.values()})))}  # fmt: skip
    readable = set(await authz.keep(db, p, "issue.read", list(issues), lambda i: authz.issue(*issues[i])))
    ok |= {h for h, i in owner.items() if i in readable}
    ok |= _documents(hits, att, readable)
    proj_ids = [uuid.UUID(h["id"]) for h in hits if h["kind"] == "Project"]
    ms = {m.id: m.project_id for m in await db.scalars(
        select(Milestone).where(Milestone.id.in_([uuid.UUID(h["id"]) for h in hits if h["kind"] == "Milestone"])))}  # fmt: skip
    projects = {pr.id: (pr, t) for pr, t in await db.execute(
        select(Project, Team).join(Team, Project.team_id == Team.id).where(Project.id.in_(proj_ids + list(ms.values()))))}  # fmt: skip
    good = set(await authz.keep(db, p, "project.read", list(projects), lambda x: authz.project(*projects[x])))
    ok |= {str(x) for x in proj_ids if x in good} | {str(m) for m, pr in ms.items() if pr in good}
    arts = list(await db.scalars(select(Artifact).where(Artifact.id.in_(
        [uuid.UUID(h["id"]) for h in hits if h["kind"] == "Artifact"]))))  # fmt: skip
    ok |= {str(a.id) for a in await authz.keep(db, p, "artifact.read", arts, authz.artifact)}
    views = await db.scalars(
        select(View).where(View.id.in_([uuid.UUID(h["id"]) for h in hits if h["kind"] == "View"]))
    )
    ok |= {str(v.id) for v in views if v.shared or v.owner_id == p.user_id}
    if any(h["kind"] in CODE for h in hits) and await authz.allowed(
        db, p, "repository.read", authz.workspace(ws_id)
    ):
        ok |= {h["id"] for h in hits if h["kind"] in CODE}
    if await authz.allowed(db, p, "workspace.read", authz.workspace(ws_id)):
        ok |= {h["id"] for h in hits if h["kind"] in KNOWLEDGE or h["kind"] in ("Label", "User", "Team")}
    return ok


@router.get("/{ws_id}/search")
async def search(
    ws_id: uuid.UUID,
    q: str = Query(min_length=1, max_length=300),
    kinds: list[str] | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> SearchOut:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    try:
        res = await clients.context().call(
            "search.query", {"workspace_id": str(ws_id), "q": q, "kinds": kinds, "limit": min(limit * 2, 50)}
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(503, f"search is unavailable: {type(e).__name__}") from e
    hits = res.get("items") or []
    ok = await _allowed(db, p, ws_id, hits)
    items = [
        SearchHit(**{k: h.get(k) for k in SearchHit.model_fields if k in h}) for h in hits if h["id"] in ok
    ]
    return SearchOut(q=q, items=items[:limit])
