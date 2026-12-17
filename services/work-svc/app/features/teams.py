"""Teams. Any member may create a team and becomes its team_owner; the owner invites members."""

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from .. import events
from ..db import get_db
from ..middleware import authz
from ..middleware.principal import Principal, current
from ..models import Project, ProjectMember, Team, TeamMember, TeamRole, User, WorkspaceMember
from ..schemas import TeamCreate, TeamMemberIn, TeamMemberOut, TeamOut, TeamUpdate, UserOut
from ..utils import access
from ..utils.errors import conflict, invalid, not_found

router = APIRouter(prefix="/api/v1", tags=["teams"])
NEEDS_OWNER = "a team needs at least one owner: make someone else owner first"


def orphans(owners: int, current: TeamRole | None, new: TeamRole | None) -> bool:
    """True when this change takes the team's last owner away (a role change, or removal when new is None)."""
    return current == TeamRole.owner and new != TeamRole.owner and owners <= 1


async def _owners(db: AsyncSession, team_id: uuid.UUID) -> int:
    q = select(func.count()).where(TeamMember.team_id == team_id, TeamMember.role == TeamRole.owner)
    return int(await db.scalar(q) or 0)


def team_out(t: Team, my_role: TeamRole | None = None) -> TeamOut:
    out = TeamOut.model_validate(t)
    out.estimate_options = access.estimate_options(t)
    out.my_role = my_role
    return out


async def _my_roles(db: AsyncSession, p: Principal) -> dict[uuid.UUID, TeamRole]:
    rows = await db.execute(
        select(TeamMember.team_id, TeamMember.role).where(TeamMember.user_id == p.user_id)
    )
    return dict(rows.all())


@router.get("/workspaces/{ws_id}/teams")
async def list_teams(
    ws_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[TeamOut]:
    await authz.check(db, p, "workspace.read", authz.workspace(ws_id))
    mine = await _my_roles(db, p)
    rows = (await db.execute(select(Team).where(Team.workspace_id == ws_id).order_by(Team.name))).scalars()
    return [team_out(t, mine.get(t.id)) for t in rows]


@router.post("/workspaces/{ws_id}/teams", status_code=201)
async def create_team(
    ws_id: uuid.UUID, body: TeamCreate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TeamOut:
    await authz.check(db, p, "team.create", authz.workspace(ws_id))
    if await db.scalar(select(Team.id).where(Team.workspace_id == ws_id, Team.key == body.key)):
        raise conflict(f"team key {body.key} already used")
    t = Team(workspace_id=ws_id, **body.model_dump())
    db.add(t)
    await db.flush()
    db.add(TeamMember(team_id=t.id, user_id=p.user_id, role=TeamRole.owner))
    out = team_out(t, TeamRole.owner)
    await events.commit(db, p, ws_id=ws_id, entity="team", entity_id=t.id, action="created", data=out)
    me = UserOut.model_validate(await db.get(User, p.user_id))
    await events.commit(db, p, ws_id=ws_id, entity="team_member", entity_id=t.id, action="updated",
                        changes={"member": str(p.user_id), "role": TeamRole.owner.value},
                        data={"user": me, "role": TeamRole.owner})  # fmt: skip
    return out


@router.get("/teams/{team_id}")
async def get_team(
    team_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TeamOut:
    t = await access.team(db, p, team_id)
    await authz.check(db, p, "team.read", authz.team(t))
    return team_out(t, (await _my_roles(db, p)).get(t.id))


@router.patch("/teams/{team_id}")
async def update_team(
    team_id: uuid.UUID, body: TeamUpdate, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> TeamOut:
    t = await access.team(db, p, team_id)
    await authz.check(db, p, "team.update", authz.team(t))
    data = body.model_dump(exclude_unset=True)
    for k, v in data.items():
        setattr(t, k, v)
    await db.flush()
    out = team_out(t, (await _my_roles(db, p)).get(t.id))
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="team", entity_id=t.id, action="updated", changes=data, data=out
    )
    return out


@router.get("/teams/{team_id}/members")
async def list_team_members(
    team_id: uuid.UUID, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> list[TeamMemberOut]:
    t = await access.team(db, p, team_id)
    await authz.check(db, p, "team.read", authz.team(t))
    rows = await db.execute(
        select(User, TeamMember.role)
        .join(TeamMember, TeamMember.user_id == User.id)
        .where(TeamMember.team_id == t.id)
        .order_by(TeamMember.role != TeamRole.owner, func.lower(User.name))  # owners first, then by name
    )
    return [TeamMemberOut(user=UserOut.model_validate(u), role=r) for u, r in rows]


@router.put("/teams/{team_id}/members")
async def invite_to_team(
    team_id: uuid.UUID,
    body: TeamMemberIn,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> TeamMemberOut:
    """Add a member of the same workspace to the team, or change a member's role (R83). Never the last owner away."""
    t = await access.team(db, p, team_id, lock=True)  # lock: two owners demoting each other at once
    await authz.check(db, p, "team.invite", authz.team(t))
    in_ws = await db.scalar(
        select(WorkspaceMember.id).where(
            WorkspaceMember.workspace_id == t.workspace_id, WorkspaceMember.user_id == body.user_id
        )
    )
    if not in_ws:
        raise invalid("user is not a member of this workspace")
    m = await db.scalar(
        select(TeamMember).where(TeamMember.team_id == t.id, TeamMember.user_id == body.user_id)
    )
    if m:
        if orphans(await _owners(db, t.id), m.role, body.role):
            raise conflict(NEEDS_OWNER)
        m.role = body.role
    else:
        db.add(TeamMember(team_id=t.id, user_id=body.user_id, role=body.role))
    out = TeamMemberOut(user=UserOut.model_validate(await db.get(User, body.user_id)), role=body.role)
    await events.commit(
        db, p, ws_id=t.workspace_id, entity="team_member", entity_id=t.id, action="updated", data=out
    )
    return out


@router.delete("/teams/{team_id}/members/{user_id}", status_code=204)
async def remove_from_team(
    team_id: uuid.UUID,
    user_id: uuid.UUID,
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> None:
    """Remove someone from the team and from the team's projects (R83). The last owner stays (409)."""
    t = await access.team(db, p, team_id, lock=True)
    await authz.check(db, p, "team.invite", authz.team(t))
    m = await db.scalar(select(TeamMember).where(TeamMember.team_id == t.id, TeamMember.user_id == user_id))
    if not m:
        raise not_found("team member")
    if orphans(await _owners(db, t.id), m.role, None):
        raise conflict(NEEDS_OWNER)
    await db.delete(m)
    in_team = select(Project.id).where(Project.team_id == t.id)
    gone = await db.execute(
        delete(ProjectMember).where(ProjectMember.user_id == user_id, ProjectMember.project_id.in_(in_team))
    )
    await events.commit(
        db,
        p,
        ws_id=t.workspace_id,
        entity="team_member",
        entity_id=t.id,
        action="deleted",
        changes={"user_id": user_id, "projects_left": gone.rowcount},
    )
