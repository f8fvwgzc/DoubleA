"""Row loaders: 404 when a row does not exist. They decide nothing.

Who may see or change a row, tenant boundary included, is Cedar's call (policies/guards.cedar).
"""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ESTIMATE_SCALES, EstimateType, Issue, Milestone, Project, Task, Team, Workspace
from .errors import invalid, not_found


async def workspace(db: AsyncSession, p, ws_id: uuid.UUID) -> Workspace:
    ws = await db.get(Workspace, ws_id)
    if not ws:
        raise not_found("workspace")
    return ws


async def team(db: AsyncSession, p, team_id: uuid.UUID, lock: bool = False) -> Team:
    t = await db.get(Team, team_id, with_for_update=lock)
    if not t:
        raise not_found("team")
    return t


async def project(db: AsyncSession, p, project_id: uuid.UUID) -> tuple[Project, Team]:
    pr = await db.get(Project, project_id)
    if not pr:
        raise not_found("project")
    return pr, await team(db, p, pr.team_id)


async def milestone(db: AsyncSession, p, milestone_id: uuid.UUID) -> tuple[Milestone, Project, Team]:
    m = await db.get(Milestone, milestone_id)
    if not m:
        raise not_found("milestone")
    pr, t = await project(db, p, m.project_id)
    return m, pr, t


async def issue(db: AsyncSession, p, issue_id: uuid.UUID) -> tuple[Issue, Team]:
    i = await db.get(Issue, issue_id)
    if not i:
        raise not_found("issue")
    return i, await team(db, p, i.team_id)


async def task(db: AsyncSession, p, task_id: uuid.UUID) -> tuple[Task, Issue, Team]:
    t = await db.get(Task, task_id)
    if not t:
        raise not_found("task")
    i, tm = await issue(db, p, t.issue_id)
    return t, i, tm


def estimate_options(t: Team) -> list[int]:
    if t.estimate_type == EstimateType.not_used:
        return []
    scale = ESTIMATE_SCALES[t.estimate_type][: 7 if t.estimate_extended else 5]
    return ([0] if t.estimate_allow_zero else []) + scale


def check_estimate(t: Team, value: int | None) -> None:
    if value is not None and value not in (opts := estimate_options(t)):
        raise invalid(f"estimate {value} is not allowed for team {t.key}; allowed: {opts}")
