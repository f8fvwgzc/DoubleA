"""Skill registry (R82, shown on /organization): reusable instructions an agent or a chat can use.

Skills live in oce-svc (`skills.*`, one registry for every workspace, like agent keys). Everyone who uses agents
(`agent.use`) lists them, for the chat's Skills picker; only agent managers (`agent.manage`: workspace admins) add,
change or delete them. Deleting a skill also removes it from every agent; chats that picked it simply stop getting it.
"""

from fastapi import APIRouter, Depends, Path
from sqlalchemy.ext.asyncio import AsyncSession

from ..db import get_db
from ..middleware.principal import Principal, current
from ..schemas import SkillIn, SkillOut
from ..utils.flags import agentic_enabled
from . import agents

router = APIRouter(prefix="/api/v1/agentic", tags=["agents"], dependencies=[Depends(agentic_enabled)])


@router.get("/skills")
async def list_skills(p: Principal = Depends(current), db: AsyncSession = Depends(get_db)) -> list[SkillOut]:
    await agents.in_workspace(db, p, "agent.use")
    return [SkillOut.model_validate(s) for s in await agents.oce("skills.list", {})]


@router.put("/skills")
async def save_skill(
    body: SkillIn, p: Principal = Depends(current), db: AsyncSession = Depends(get_db)
) -> SkillOut:
    """Create or update by key. A changed name, description or body bumps `version`."""
    await agents.in_workspace(db, p, "agent.manage")
    return SkillOut.model_validate(await agents.oce("skills.upsert", {"skill": body.model_dump()}))


@router.delete("/skills/{key}", status_code=204)
async def delete_skill(
    key: str = Path(pattern=r"^[a-z][a-z0-9-]{1,79}$"),
    p: Principal = Depends(current),
    db: AsyncSession = Depends(get_db),
) -> None:
    await agents.in_workspace(db, p, "agent.manage")
    await agents.oce("skills.delete", {"key": key})
