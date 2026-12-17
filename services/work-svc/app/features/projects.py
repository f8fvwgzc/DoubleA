"""Projects, project members (lead), milestones."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Issue, Milestone, Project, ProjectMember, ProjectRole, Status, Team, TeamMember
from ..schemas import MilestoneIn, MilestoneOut, ProjectCreate, ProjectMemberIn, ProjectOut, ProjectUpdate
from ..utils import access
from ..utils.errors import invalid

router = APIRouter(prefix="/api/v1", tags=["projects"])


async def outs(db: AsyncSession, projects: list[Project]) -> list[ProjectOut]:
    """ProjectOut with progress (done / not canceled) and lead id."""
    ids = [x.id for x in projects]
    prog, leads = {}, {}
    if ids:
        rows = await db.execute(
            select(
                Issue.project_id,
                func.count().filter(Issue.status != Status.canceled),
                func.sum(case((Issue.status == Status.done, 1), else_=0)),
            )
            .where(Issue.project_id.in_(ids))
            .group_by(Issue.project_id)
        )
        prog = {pid: (float(done or 0) / total if total else 0.0) for pid, total, done in rows}
        rows = await db.execute(
            select(ProjectMember.project_id, ProjectMember.user_id).where(
                ProjectMember.project_id.in_(ids), ProjectMember.role == ProjectRole.lead
            )
        )
        leads = dict(rows.all())
    out = []
    for pr in projects:
        o = ProjectOut.model_validate(pr)
        o.progress, o.lead_id = prog.get(pr.id, 0.0), leads.get(pr.id)
        out.append(o)
    return out


@router.get("/workspaces/{ws_id}/projects")
async def list_workspace_projects(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[ProjectOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    q = select(Project).join(Team, Team.id == Project.team_id).where(Team.workspace_id == ws_id)
    return await outs(db, list((await db.execute(q.order_by(Project.sort_order, Project.name))).scalars()))


@router.post("/teams/{team_id}/projects", status_code=201)
async def create_project(
    team_id: uuid.UUID,
    body: ProjectCreate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    t = await access.team(db, p, team_id)
    await authz.check(db, p, "project.create", authz.team(t))
    pr = Project(team_id=t.id, **body.model_dump())
    db.add(pr)
    await db.flush()
    await db.refresh(pr, ["milestones"])
    out = (await outs(db, [pr]))[0]
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="project", entity_id=pr.id, action="created", data=out
    )
    return out


@router.get("/projects/{project_id}")
async def get_project(
    project_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> ProjectOut:
    pr, t = await access.project(db, p, project_id)
    await authz.check(db, p, "project.read", authz.project(pr, t))
    return (await outs(db, [pr]))[0]


@router.patch("/projects/{project_id}")
async def update_project(
    project_id: uuid.UUID,
    body: ProjectUpdate,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    pr, t = await access.project(db, p, project_id)
    await authz.check(db, p, "project.update", authz.project(pr, t))
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(pr, k, v)
    await db.flush()
    await db.refresh(pr, ["milestones"])
    out = (await outs(db, [pr]))[0]
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="project",
        entity_id=pr.id,
        action="updated",
        changes=data,
        data=out,
    )
    return out


@router.put("/projects/{project_id}/members")
async def set_project_member(
    project_id: uuid.UUID,
    body: ProjectMemberIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> ProjectOut:
    """Team owner adds a team member to the project, or makes them project_lead."""
    pr, t = await access.project(db, p, project_id)
    await authz.check(db, p, "project.assign_lead", authz.project(pr, t))
    if not await db.scalar(
        select(TeamMember.id).where(TeamMember.team_id == t.id, TeamMember.user_id == body.user_id)
    ):
        raise invalid("invite the user into the team first")
    m = await db.scalar(
        select(ProjectMember).where(ProjectMember.project_id == pr.id, ProjectMember.user_id == body.user_id)
    )
    if m:
        m.role = body.role
    else:
        db.add(ProjectMember(project_id=pr.id, user_id=body.user_id, role=body.role))
    await db.flush()
    out = (await outs(db, [pr]))[0]
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="project", entity_id=pr.id, action="updated",
        changes={"member": body.user_id, "role": body.role}, data=out,
    )  # fmt: skip
    return out


@router.post("/projects/{project_id}/milestones", status_code=201)
async def create_milestone(
    project_id: uuid.UUID,
    body: MilestoneIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> MilestoneOut:
    pr, t = await access.project(db, p, project_id)
    await authz.check(db, p, "milestone.write", authz.project(pr, t))
    m = Milestone(project_id=pr.id, **body.model_dump())
    db.add(m)
    await db.flush()
    out = MilestoneOut.model_validate(m)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="milestone", entity_id=m.id, action="created", data=out
    )
    return out


@router.patch("/milestones/{milestone_id}")
async def update_milestone(
    milestone_id: uuid.UUID,
    body: MilestoneIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> MilestoneOut:
    m, pr, t = await access.milestone(db, p, milestone_id)
    await authz.check(db, p, "milestone.write", authz.project(pr, t))
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    await db.flush()
    out = MilestoneOut.model_validate(m)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="milestone", entity_id=m.id, action="updated", data=out
    )
    return out


@router.delete("/milestones/{milestone_id}", status_code=204)
async def delete_milestone(
    milestone_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> None:
    m, pr, t = await access.milestone(db, p, milestone_id)
    await authz.check(db, p, "milestone.write", authz.project(pr, t))
    await db.delete(m)
    await events.commit(db, p, ws_id=t.workspace_id, entity="milestone", entity_id=m.id, action="deleted")
