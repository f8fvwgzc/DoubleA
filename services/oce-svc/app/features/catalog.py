"""Skills and harness profiles JSON-RPC (R36): what an agent is made of besides its prompt.

A skill is a text that goes into the prompt of every agent that has it (layer 3). A harness profile says how a run
executes (docs/harness.md). Both are shared by every workspace. features/registry.py imports this module, so its
methods are registered with the registry's.
"""

from pydantic import BaseModel, Field
from sqlalchemy import select

from ..db import Session
from ..models import Agent, HarnessProfile, Skill
from .execute import as_dict
from .rpc import not_found, rpc

KEY = r"^[a-z][a-z0-9-]{1,79}$"  # the key of an agent, a skill and a harness profile


class SkillIn(BaseModel):
    key: str = Field(pattern=KEY)
    name: str
    description: str = ""
    body: str = ""


class HarnessIn(BaseModel):
    key: str = Field(pattern=KEY)
    description: str = ""
    runner: str = Field(pattern=r"^(oce|codex)$")
    model: str = "openai/gpt-5.6-terra"
    reasoning_effort: str = Field(default="medium", pattern=r"^(minimal|low|medium|high|xhigh|max)$")
    sandbox: str = Field(default="read-only", pattern=r"^(read-only|workspace-write)$")
    approval: str = Field(default="every-write", pattern=r"^(every-write|on-request|never)$")
    network: str = Field(default="off", pattern=r"^(off|on)$")
    output: str = Field(default="text", pattern=r"^(text|json)$")
    max_output_tokens: int = Field(default=2000, ge=100, le=64000)
    timeout_s: int = Field(default=600, ge=10, le=7200)
    max_tool_calls: int = Field(default=20, ge=0, le=500)
    max_concurrent: int = Field(default=2, ge=1, le=50)


@rpc.method("skills.list")
async def skills_list() -> list[dict]:
    async with Session() as db:
        return [as_dict(s) for s in (await db.execute(select(Skill).order_by(Skill.key))).scalars()]


@rpc.method("skills.upsert")
async def skills_upsert(skill: dict) -> dict:
    s_in = SkillIn.model_validate(skill)
    async with Session() as db:
        s = await db.get(Skill, s_in.key)
        if s is None:
            s = Skill(key=s_in.key, version=0)
            db.add(s)
        if (s.body, s.name, s.description) != (s_in.body, s_in.name, s_in.description):
            s.version = (s.version or 0) + 1
        s.name, s.description, s.body = s_in.name, s_in.description, s_in.body
        await db.commit()
        return as_dict(s)


@rpc.method("skills.delete")
async def skills_delete(key: str) -> dict:
    """Removes the skill and takes it off every agent. Runs that started keep what they loaded."""
    async with Session() as db:
        s = await db.get(Skill, key)
        if s is None:
            raise not_found(f"skill '{key}'")
        for a in (await db.execute(select(Agent))).scalars():
            if key in (a.skills or []):
                a.skills = [x for x in a.skills if x != key]
        await db.delete(s)
        await db.commit()
    return {"key": key, "deleted": True}


@rpc.method("harness.list")
async def harness_list() -> list[dict]:
    async with Session() as db:
        return [
            as_dict(h)
            for h in (await db.execute(select(HarnessProfile).order_by(HarnessProfile.key))).scalars()
        ]


@rpc.method("harness.upsert")
async def harness_upsert(harness: dict) -> dict:
    h_in = HarnessIn.model_validate(harness)
    async with Session() as db:
        h = await db.get(HarnessProfile, h_in.key) or HarnessProfile(key=h_in.key)
        for f, v in h_in.model_dump().items():
            setattr(h, f, v)
        db.add(h)
        await db.commit()
        return as_dict(h)
