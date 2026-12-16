"""Load a resource and check it belongs to the caller's workspace (404 otherwise)."""
import uuid

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from .auth.deps import Principal, check_workspace
from .models import ESTIMATE_SCALES, EstimateType, Issue, Project, Task, Team, Workspace


def _404(what: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"{what} not found")


async def workspace(db: AsyncSession, p: Principal, ws_id: uuid.UUID) -> Workspace:
    ws = await db.get(Workspace, ws_id)
    if not ws:
        raise _404("workspace")
    check_workspace(p, ws.id)
    return ws


async def team(db: AsyncSession, p: Principal, team_id: uuid.UUID, lock: bool = False) -> Team:
    t = await db.get(Team, team_id, with_for_update=lock)
    if not t:
        raise _404("team")
    check_workspace(p, t.workspace_id)
    return t


async def project(db: AsyncSession, p: Principal, project_id: uuid.UUID) -> tuple[Project, Team]:
    pr = await db.get(Project, project_id)
    if not pr:
        raise _404("project")
    return pr, await team(db, p, pr.team_id)


async def issue(db: AsyncSession, p: Principal, issue_id: uuid.UUID) -> tuple[Issue, Team]:
    i = await db.get(Issue, issue_id)
    if not i:
        raise _404("issue")
    return i, await team(db, p, i.team_id)


async def task(db: AsyncSession, p: Principal, task_id: uuid.UUID) -> tuple[Task, Issue, Team]:
    t = await db.get(Task, task_id)
    if not t:
        raise _404("task")
    i, tm = await issue(db, p, t.issue_id)
    return t, i, tm


def estimate_options(t: Team) -> list[int]:
    if t.estimate_type == EstimateType.not_used:
        return []
    scale = ESTIMATE_SCALES[t.estimate_type][: 7 if t.estimate_extended else 5]
    return ([0] if t.estimate_allow_zero else []) + scale


def check_estimate(t: Team, value: int | None) -> None:
    if value is None:
        return
    opts = estimate_options(t)
    if value not in opts:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"estimate {value} is not allowed for team {t.key} ({t.estimate_type.value}); allowed: {opts}",
        )
