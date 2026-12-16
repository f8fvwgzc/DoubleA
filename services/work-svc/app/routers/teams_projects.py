import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import access
from ..auth import roles as R
from ..auth.deps import Principal, current_principal, require
from ..clients import edge, graph_sync, node
from ..db import get_db
from ..models import Issue, Label, Milestone, Project, Status, Team, TeamMember
from ..schemas import (
    LabelIn,
    LabelOut,
    MilestoneIn,
    MilestoneOut,
    ProjectCreate,
    ProjectOut,
    ProjectUpdate,
    TeamCreate,
    TeamOut,
    TeamUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["teams", "projects"])


def team_out(t: Team) -> TeamOut:
    out = TeamOut.model_validate(t)
    out.estimate_options = access.estimate_options(t)
    return out


# ---------- teams ----------
@router.get("/workspaces/{ws_id}/teams", tags=["teams"])
async def list_teams(ws_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[TeamOut]:
    await access.workspace(db, p, ws_id)
    rows = (await db.execute(select(Team).where(Team.workspace_id == ws_id).order_by(Team.name))).scalars()
    return [team_out(t) for t in rows]


@router.post("/workspaces/{ws_id}/teams", tags=["teams"], status_code=201)
async def create_team(ws_id: uuid.UUID, body: TeamCreate, p: Principal = Depends(require(R.TEAM_MANAGE)), db: AsyncSession = Depends(get_db)) -> TeamOut:
    await access.workspace(db, p, ws_id)
    if (await db.execute(select(Team).where(Team.workspace_id == ws_id, Team.key == body.key))).scalar_one_or_none():
        raise HTTPException(409, f"team key {body.key} already used")
    t = Team(workspace_id=ws_id, **body.model_dump())
    db.add(t)
    await db.flush()
    db.add(TeamMember(team_id=t.id, user_id=p.user.id, is_lead=True))
    await db.commit()
    graph_sync([node("Team", t.id, name=t.name, key=t.key)], [edge("Team", t.id, "IN_WORKSPACE", "Workspace", ws_id)])
    return team_out(t)


@router.get("/teams/{team_id}", tags=["teams"])
async def get_team(team_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> TeamOut:
    return team_out(await access.team(db, p, team_id))


@router.patch("/teams/{team_id}", tags=["teams"])
async def update_team(team_id: uuid.UUID, body: TeamUpdate, p: Principal = Depends(require(R.TEAM_MANAGE)), db: AsyncSession = Depends(get_db)) -> TeamOut:
    t = await access.team(db, p, team_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(t, k, v)
    await db.commit()
    return team_out(t)


# ---------- projects ----------
async def _progress(db: AsyncSession, project_ids: list[uuid.UUID]) -> dict[uuid.UUID, float]:
    if not project_ids:
        return {}
    rows = (
        await db.execute(
            select(
                Issue.project_id,
                func.count().filter(Issue.status != Status.canceled),
                func.sum(case((Issue.status == Status.done, 1), else_=0)),
            )
            .where(Issue.project_id.in_(project_ids))
            .group_by(Issue.project_id)
        )
    ).all()
    return {pid: (float(done or 0) / total if total else 0.0) for pid, total, done in rows}


@router.get("/teams/{team_id}/projects", tags=["projects"])
async def list_projects(team_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[ProjectOut]:
    await access.team(db, p, team_id)
    projects = list((await db.execute(select(Project).where(Project.team_id == team_id).order_by(Project.created_at))).scalars())
    prog = await _progress(db, [x.id for x in projects])
    out = []
    for pr in projects:
        o = ProjectOut.model_validate(pr)
        o.progress = prog.get(pr.id, 0.0)
        out.append(o)
    return out


@router.post("/teams/{team_id}/projects", tags=["projects"], status_code=201)
async def create_project(team_id: uuid.UUID, body: ProjectCreate, p: Principal = Depends(require(R.PROJECT_WRITE)), db: AsyncSession = Depends(get_db)) -> ProjectOut:
    t = await access.team(db, p, team_id)
    pr = Project(team_id=t.id, **body.model_dump())
    db.add(pr)
    await db.commit()
    await db.refresh(pr, ["milestones"])
    graph_sync([node("Project", pr.id, name=pr.name, status=pr.status)], [edge("Project", pr.id, "OWNED_BY_TEAM", "Team", t.id)])
    return ProjectOut.model_validate(pr)


@router.get("/projects/{project_id}", tags=["projects"])
async def get_project(project_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> ProjectOut:
    pr, _ = await access.project(db, p, project_id)
    o = ProjectOut.model_validate(pr)
    o.progress = (await _progress(db, [pr.id])).get(pr.id, 0.0)
    return o


@router.patch("/projects/{project_id}", tags=["projects"])
async def update_project(project_id: uuid.UUID, body: ProjectUpdate, p: Principal = Depends(require(R.PROJECT_WRITE)), db: AsyncSession = Depends(get_db)) -> ProjectOut:
    pr, _ = await access.project(db, p, project_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(pr, k, v)
    await db.commit()
    await db.refresh(pr, ["milestones"])
    graph_sync([node("Project", pr.id, name=pr.name, status=pr.status)])
    return ProjectOut.model_validate(pr)


# ---------- milestones ----------
@router.post("/projects/{project_id}/milestones", tags=["projects"], status_code=201)
async def create_milestone(project_id: uuid.UUID, body: MilestoneIn, p: Principal = Depends(require(R.PROJECT_WRITE)), db: AsyncSession = Depends(get_db)) -> MilestoneOut:
    pr, _ = await access.project(db, p, project_id)
    m = Milestone(project_id=pr.id, **body.model_dump())
    db.add(m)
    await db.commit()
    graph_sync([node("Milestone", m.id, name=m.name)], [edge("Milestone", m.id, "OF_PROJECT", "Project", pr.id)])
    return MilestoneOut.model_validate(m)


@router.patch("/milestones/{milestone_id}", tags=["projects"])
async def update_milestone(milestone_id: uuid.UUID, body: MilestoneIn, p: Principal = Depends(require(R.PROJECT_WRITE)), db: AsyncSession = Depends(get_db)) -> MilestoneOut:
    m = await db.get(Milestone, milestone_id)
    if not m:
        raise HTTPException(404, "milestone not found")
    await access.project(db, p, m.project_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(m, k, v)
    await db.commit()
    return MilestoneOut.model_validate(m)


@router.delete("/milestones/{milestone_id}", tags=["projects"], status_code=204)
async def delete_milestone(milestone_id: uuid.UUID, p: Principal = Depends(require(R.PROJECT_WRITE)), db: AsyncSession = Depends(get_db)) -> None:
    m = await db.get(Milestone, milestone_id)
    if not m:
        raise HTTPException(404, "milestone not found")
    await access.project(db, p, m.project_id)
    await db.delete(m)
    await db.commit()
    graph_sync([], deletes=[{"label": "Milestone", "id": str(milestone_id)}])


# ---------- labels ----------
@router.get("/workspaces/{ws_id}/labels", tags=["labels"])
async def list_labels(ws_id: uuid.UUID, p: Principal = Depends(current_principal), db: AsyncSession = Depends(get_db)) -> list[LabelOut]:
    await access.workspace(db, p, ws_id)
    return [LabelOut.model_validate(x) for x in (await db.execute(select(Label).where(Label.workspace_id == ws_id).order_by(Label.name))).scalars()]


@router.post("/workspaces/{ws_id}/labels", tags=["labels"], status_code=201)
async def create_label(ws_id: uuid.UUID, body: LabelIn, p: Principal = Depends(require(R.ISSUE_WRITE)), db: AsyncSession = Depends(get_db)) -> LabelOut:
    await access.workspace(db, p, ws_id)
    if body.team_id:
        t = await access.team(db, p, body.team_id)
        if t.workspace_id != ws_id:
            raise HTTPException(422, "team is in another workspace")
    lb = Label(workspace_id=ws_id, **body.model_dump())
    db.add(lb)
    await db.commit()
    return LabelOut.model_validate(lb)
