"""Agent registry: profiles, prompt versions, skills, harness profiles (R36).

Agent identity and membership live in work-svc (`users.kind = agent`); rows here link by `key` only.
"""

import uuid
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base


class Stamped:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Agent(Base, Stamped):
    __tablename__ = "agents"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)  # = work-svc users.agent_key
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    kind: Mapped[str] = mapped_column(String(20), default="custom")  # system | custom
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | disabled
    harness_key: Mapped[str] = mapped_column(String(80), default="chat-safe")
    skills: Mapped[list] = mapped_column(JSON, default=list)
    prompt_version: Mapped[int] = mapped_column(Integer, default=1)  # current version
    can_propose_agents: Mapped[bool] = mapped_column(Boolean, default=False)  # "May design new agents" (R32)
    # R90: the agent's home workspace (None: saved before R90, filled by the reconcile) and its own model and
    # effort on OpenClaw Enterprise (None: the workspace default / the model's default effort).
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    model: Mapped[str | None] = mapped_column(String(120))
    effort: Mapped[str | None] = mapped_column(String(20))
    # R91, agents of a control namespace: the tools they may use ("web_search", "billing.*") and the Codex plugins
    # (keys of the namespace's plugins) that are installed for their code tasks.
    tools: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")
    plugins: Mapped[list] = mapped_column(JSON, default=list, server_default="[]")


class PromptVersion(Base):
    """Layer 2 of the prompt. A changed profile is a new version; old runs keep theirs (run.prompt_version)."""

    __tablename__ = "prompt_versions"
    __table_args__ = (UniqueConstraint("agent_key", "version"),)
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid7)
    agent_key: Mapped[str] = mapped_column(String(80), index=True)
    version: Mapped[int] = mapped_column(Integer)
    # role, goals, do, dont, output_format, examples
    profile: Mapped[dict] = mapped_column(JSON, default=dict)
    body: Mapped[str] = mapped_column(Text)  # rendered markdown
    hash: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(String(80))  # work-svc user id
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Skill(Base, Stamped):
    __tablename__ = "skills"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")  # SKILL.md body
    version: Mapped[int] = mapped_column(Integer, default=1)


class HarnessProfile(Base, Stamped):
    """How a run executes (docs/harness.md). What an agent may do is Cedar's job, not this table's."""

    __tablename__ = "harness_profiles"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    description: Mapped[str] = mapped_column(Text, default="")
    runner: Mapped[str] = mapped_column(String(20))  # oce (OpenClaw Enterprise, R88) | codex
    model: Mapped[str] = mapped_column(String(120), default="openai/gpt-5.6-terra")
    reasoning_effort: Mapped[str] = mapped_column(String(20), default="medium")
    sandbox: Mapped[str] = mapped_column(String(30), default="read-only")  # read-only | workspace-write
    # every-write | on-request | never
    approval: Mapped[str] = mapped_column(String(20), default="every-write")
    network: Mapped[str] = mapped_column(String(10), default="off")  # off | on (sandbox commands)
    output: Mapped[str] = mapped_column(String(10), default="text")  # text | json
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=2000)
    timeout_s: Mapped[int] = mapped_column(Integer, default=600)
    max_tool_calls: Mapped[int] = mapped_column(Integer, default=20)
    max_concurrent: Mapped[int] = mapped_column(Integer, default=2)  # per agent per workspace
    # R91: the sandbox container of a Codex run. None: SANDBOX_IMAGE, SANDBOX_CPUS, SANDBOX_MEMORY
    image: Mapped[str | None] = mapped_column(String(300))
    cpus: Mapped[str | None] = mapped_column(String(10))
    memory: Mapped[str | None] = mapped_column(String(10))
