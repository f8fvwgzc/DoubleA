"""oce-svc: OpenClaw execution service.

Owns the agent registry (agents, skills, harness policies) and talks to the OpenClaw gateway
(ghcr.io/openclaw/openclaw) through its OpenAI-compatible HTTP API (/v1/chat/completions,
model "openclaw/<agentId>"). Only work-svc calls this service.

NON_AGENTIC=TRUE -> every call is refused (403 / JSON-RPC -32003).
"""
import asyncio
import json
import logging
import os
import re
import uuid
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import JSON, DateTime, String, Text, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from doublea_common import non_agentic
from doublea_common.jsonrpc import FORBIDDEN, JsonRpcServer, RpcError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("oce-svc")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+asyncpg://doublea:doublea@localhost:5432/doublea")
OPENCLAW_URL = os.environ.get("OPENCLAW_URL", "http://openclaw:18789").rstrip("/")
OPENCLAW_TOKEN = os.environ.get("OPENCLAW_GATEWAY_TOKEN", "")
OPENAI_KEY_SET = bool(os.environ.get("OPENAI_API_KEY"))

engine = create_async_engine(DATABASE_URL, pool_pre_ping=True, pool_size=3)
Session = async_sessionmaker(engine, expire_on_commit=False)
S = "oce"


class Base(DeclarativeBase):
    pass


class AgentRow(Base):
    __tablename__ = "agents"
    __table_args__ = {"schema": S}
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    openclaw_agent: Mapped[str] = mapped_column(String(80))  # agent id inside OpenClaw config
    instructions: Mapped[str] = mapped_column(Text, default="")
    skills: Mapped[list] = mapped_column(JSON, default=list)
    policy: Mapped[str] = mapped_column(String(80), default="default-safe")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class SkillRow(Base):
    __tablename__ = "skills"
    __table_args__ = {"schema": S}
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")  # SKILL.md body (markdown)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PolicyRow(Base):
    """Harness policy. Mirrors OpenClaw's tools.allow / tools.deny / sandbox.mode keys."""

    __tablename__ = "policies"
    __table_args__ = {"schema": S}
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")
    tools_allow: Mapped[list] = mapped_column(JSON, default=list)
    tools_deny: Mapped[list] = mapped_column(JSON, default=list)
    sandbox_mode: Mapped[str] = mapped_column(String(20), default="off")  # off | non-main | all
    require_human_approval: Mapped[bool] = mapped_column(default=True)
    max_output_tokens: Mapped[int] = mapped_column(default=2000)


class RunRow(Base):
    __tablename__ = "runs"
    __table_args__ = {"schema": S}
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    kind: Mapped[str] = mapped_column(String(30))  # chat | propose | execute
    agent_key: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))
    input: Mapped[dict] = mapped_column(JSON, default=dict)
    output: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- pydantic ----------
class Agent(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,79}$")
    name: str
    description: str = ""
    openclaw_agent: str = "assistant"
    instructions: str = ""
    skills: list[str] = []
    policy: str = "default-safe"


class Skill(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,79}$")
    name: str
    description: str = ""
    body: str = ""


class Policy(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9-]{1,79}$")
    description: str = ""
    tools_allow: list[str] = []
    tools_deny: list[str] = []
    sandbox_mode: str = Field(default="off", pattern=r"^(off|non-main|all)$")
    require_human_approval: bool = True
    max_output_tokens: int = Field(default=2000, ge=100, le=32000)


def _out(model: type[BaseModel], row) -> dict:
    return model.model_validate(row, from_attributes=True).model_dump()


# ---------- seed ----------
SEED_POLICIES = [
    Policy(key="default-safe", description="Read-only. No shell, no file writes. Humans accept every proposal.",
           tools_deny=["exec", "spawn", "shell", "fs_write", "fs_delete", "fs_move", "apply_patch"], sandbox_mode="all"),
]
SEED_SKILLS = [
    Skill(key="task-breakdown", name="Task breakdown", description="Split an issue into small, testable tasks.",
          body="Split the issue into 2-8 tasks. Each task: one clear outcome, verb first, doable in under a day. "
               "No duplicates of existing tasks. Include testing/verification as its own task when useful."),
    Skill(key="estimation", name="Linear-style estimation", description="Pick an estimate from the team scale.",
          body="Use only values from estimate_options. Small and clear = lowest value. Unknowns raise the estimate."),
]
SEED_AGENTS = [
    Agent(key="planner", name="Planner", description="Proposes tasks for an issue.", openclaw_agent="planner",
          instructions="You plan software work. Be concrete and short.", skills=["task-breakdown", "estimation"]),
    Agent(key="assistant", name="Assistant", description="Chat helper for the workspace.", openclaw_agent="assistant",
          instructions="You help a project team. Answer briefly and clearly in simple English."),
    Agent(key="coder", name="Coder", description="Executes a task (Codex harness, phase 2).", openclaw_agent="assistant",
          instructions="You write an execution plan for a coding task. Do not claim you ran anything."),
]


async def init() -> None:
    async with engine.begin() as c:
        await c.execute(text(f"CREATE SCHEMA IF NOT EXISTS {S}"))
        await c.run_sync(Base.metadata.create_all)
    async with Session() as db:
        for model, row_cls, items in ((Policy, PolicyRow, SEED_POLICIES), (Skill, SkillRow, SEED_SKILLS), (Agent, AgentRow, SEED_AGENTS)):
            for it in items:
                if not await db.get(row_cls, it.key):
                    db.add(row_cls(**it.model_dump()))
        await db.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    for attempt in range(30):
        try:
            await init()
            break
        except Exception as e:  # noqa: BLE001
            log.warning("db not ready (%s), retry %d", e, attempt)
            await asyncio.sleep(2)
    log.info("oce-svc ready (NON_AGENTIC=%s, openai_key=%s)", non_agentic(), OPENAI_KEY_SET)
    yield


app = FastAPI(title="DoubleA oce-svc", version="0.1.0", lifespan=lifespan)


async def guard(_: Request) -> None:
    if non_agentic():
        raise RpcError(FORBIDDEN, "agentic features are disabled (NON_AGENTIC=TRUE)")


rpc = JsonRpcServer(guard=guard)


# ---------- registry ----------
@rpc.method("agents.list")
async def agents_list() -> list[dict]:
    async with Session() as db:
        return [_out(Agent, r) for r in (await db.execute(select(AgentRow).order_by(AgentRow.key))).scalars()]


@rpc.method("agents.upsert")
async def agents_upsert(agent: dict) -> dict:
    a = Agent.model_validate(agent)
    async with Session() as db:
        await db.merge(AgentRow(**a.model_dump()))
        await db.commit()
    return a.model_dump()


@rpc.method("skills.list")
async def skills_list() -> list[dict]:
    async with Session() as db:
        return [_out(Skill, r) for r in (await db.execute(select(SkillRow).order_by(SkillRow.key))).scalars()]


@rpc.method("skills.upsert")
async def skills_upsert(skill: dict) -> dict:
    s = Skill.model_validate(skill)
    async with Session() as db:
        await db.merge(SkillRow(**s.model_dump()))
        await db.commit()
    return s.model_dump()


@rpc.method("policies.list")
async def policies_list() -> list[dict]:
    async with Session() as db:
        return [_out(Policy, r) for r in (await db.execute(select(PolicyRow).order_by(PolicyRow.key))).scalars()]


@rpc.method("policies.upsert")
async def policies_upsert(policy: dict) -> dict:
    p = Policy.model_validate(policy)
    async with Session() as db:
        await db.merge(PolicyRow(**p.model_dump()))
        await db.commit()
    return p.model_dump()


# ---------- OpenClaw ----------
async def load_agent(key: str) -> tuple[AgentRow, list[SkillRow], PolicyRow | None]:
    async with Session() as db:
        a = await db.get(AgentRow, key)
        if not a:
            raise RpcError(-32004, f"agent '{key}' not found")
        skills = list((await db.execute(select(SkillRow).where(SkillRow.key.in_(a.skills or [])))).scalars())
        pol = await db.get(PolicyRow, a.policy)
        return a, skills, pol


def system_prompt(a: AgentRow, skills: list[SkillRow], pol: PolicyRow | None) -> str:
    parts = [a.instructions or f"You are {a.name}."]
    for s in skills:
        parts.append(f"## Skill: {s.name}\n{s.body}")
    if pol:
        parts.append(f"## Policy ({pol.key})\n{pol.description}\nNever run tools denied by policy: {', '.join(pol.tools_deny) or 'none'}.")
    return "\n\n".join(parts)


def _headers(session: str | None = None) -> dict[str, str]:
    h = {"Authorization": f"Bearer {OPENCLAW_TOKEN}"}
    if session:
        h["x-openclaw-session-key"] = session
    return h


def _no_key() -> RpcError:
    return RpcError(-32010, "No OpenAI API key yet. Run `make openai-key` to add it as a k8s Secret.")


async def complete(agent_key: str, messages: list[dict], session: str | None = None) -> str:
    if not OPENAI_KEY_SET:
        raise _no_key()
    a, skills, pol = await load_agent(agent_key)
    body = {
        "model": f"openclaw/{a.openclaw_agent}",
        "messages": [{"role": "system", "content": system_prompt(a, skills, pol)}, *messages],
        "max_tokens": pol.max_output_tokens if pol else 2000,
    }
    if session:
        body["user"] = session
    async with httpx.AsyncClient(timeout=httpx.Timeout(240, connect=5)) as c:
        r = await c.post(f"{OPENCLAW_URL}/v1/chat/completions", json=body, headers=_headers(session))
    if r.status_code != 200:
        raise RpcError(-32011, f"openclaw {r.status_code}: {r.text[:300]}")
    return r.json()["choices"][0]["message"]["content"] or ""


async def save_run(kind: str, agent_key: str, status: str, inp: dict, out: str) -> str:
    async with Session() as db:
        row = RunRow(kind=kind, agent_key=agent_key, status=status, input=inp, output=out[:20000])
        db.add(row)
        await db.commit()
        return str(row.id)


# ---------- task proposals ----------
PROPOSE_FORMAT = (
    'Reply with JSON only, no prose: {"tasks":[{"title":"...","description":"...","estimate":<number or null>}]}'
)


def parse_tasks(raw: str) -> list[dict]:
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        raise RpcError(-32012, "agent did not return JSON")
    data = json.loads(m.group(0))
    out = []
    for t in data.get("tasks", [])[:12]:
        title = str(t.get("title", "")).strip()
        if title:
            est = t.get("estimate")
            out.append({"title": title[:500], "description": (t.get("description") or None), "estimate": est if isinstance(est, int) else None})
    return out


@rpc.method("tasks.propose")
async def tasks_propose(agent_key: str, issue: dict) -> dict:
    msg = f"Propose tasks for this issue.\n{PROPOSE_FORMAT}\n\nIssue:\n{json.dumps(issue, ensure_ascii=False, indent=1)}"
    raw = await complete(agent_key, [{"role": "user", "content": msg}], session=f"propose:{issue.get('identifier')}")
    try:
        tasks = parse_tasks(raw)
    except (json.JSONDecodeError, RpcError) as e:
        await save_run("propose", agent_key, "error", issue, raw)
        raise RpcError(-32012, f"could not read agent answer: {e}") from e
    await save_run("propose", agent_key, "ok", issue, raw)
    return {"agent_key": agent_key, "tasks": tasks}


@rpc.method("tasks.execute")
async def tasks_execute(agent_key: str, task: dict) -> dict:
    """Phase 1: the agent writes an execution plan (no tools run).
    Phase 2: run through OpenClaw's bundled Codex harness (codex app-server) under the policy."""
    plan = await complete(agent_key, [{"role": "user", "content": f"Write a step-by-step execution plan for task {task.get('issue')}: {task.get('title')}\n{task.get('description', '')}"}])
    run_id = await save_run("execute", agent_key, "planned", task, plan)
    return {"run_id": run_id, "status": "planned", "mode": "plan-only", "output": plan}


@rpc.method("system.status")
async def system_status() -> dict:
    out: dict[str, Any] = {"openai_key": OPENAI_KEY_SET, "openclaw_url": OPENCLAW_URL}
    try:
        async with httpx.AsyncClient(timeout=5) as c:
            h = await c.get(f"{OPENCLAW_URL}/healthz")
            m = await c.get(f"{OPENCLAW_URL}/v1/models", headers=_headers())
        out["openclaw_health"] = h.json() if h.status_code == 200 else h.status_code
        out["openclaw_agents"] = [x["id"] for x in m.json().get("data", [])] if m.status_code == 200 else m.status_code
    except httpx.HTTPError as e:
        out["openclaw_health"] = f"unreachable: {e}"
    return out


app.include_router(rpc.router)


@app.get("/healthz", tags=["system"])
async def healthz() -> dict:
    return {"ok": True, "non_agentic": non_agentic()}


# ---------- chat stream (SSE) ----------
class ChatIn(BaseModel):
    agent_key: str = "assistant"
    message: str
    session: str
    user_name: str | None = None
    context: str | None = None


def sse(event: str, data: Any) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()


@app.post("/v1/chat/stream", tags=["chat"])
async def chat_stream(body: ChatIn):
    if non_agentic():
        raise HTTPException(403, "agentic features are disabled (NON_AGENTIC=TRUE)")
    try:
        a, skills, pol = await load_agent(body.agent_key)
    except RpcError as e:
        raise HTTPException(404, e.message) from e

    async def gen():
        if not OPENAI_KEY_SET:
            yield sse("error", _no_key().message)
            return
        sys_prompt = system_prompt(a, skills, pol)
        if body.context:
            sys_prompt += f"\n\n## Context\n{body.context}"
        req = {
            "model": f"openclaw/{a.openclaw_agent}",
            "stream": True,
            "user": body.session,
            "messages": [{"role": "system", "content": sys_prompt}, {"role": "user", "content": body.message}],
        }
        full = []
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as c:
                async with c.stream("POST", f"{OPENCLAW_URL}/v1/chat/completions", json=req, headers=_headers(body.session)) as r:
                    if r.status_code != 200:
                        yield sse("error", f"openclaw {r.status_code}: {(await r.aread()).decode(errors='replace')[:300]}")
                        return
                    async for line in r.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            delta = json.loads(data)["choices"][0].get("delta", {}).get("content")
                        except (json.JSONDecodeError, KeyError, IndexError):
                            continue
                        if delta:
                            full.append(delta)
                            yield sse("delta", delta)
            yield sse("done", {"agent": a.key})
        except httpx.HTTPError as e:
            yield sse("error", f"openclaw unreachable: {e}")
        finally:
            await save_run("chat", a.key, "ok" if full else "error", {"session": body.session}, "".join(full))

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
