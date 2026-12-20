"""Defaults written at startup when missing (never overwritten): harness profiles and skills.

No agent is built in (R89): a workspace starts with none. Admins and team owners create each one with
"+ New agent" (work-svc PUT /agents -> `agents.upsert` here).
"""

import logging

from .db import Session
from .models import HarnessProfile, Skill

log = logging.getLogger("oce.seeds")

HARNESS = [
    dict(key="chat-safe", runner="oce", output="text", max_output_tokens=2000, timeout_s=300, max_tool_calls=20,
         max_concurrent=4, description="Chat and Q&A through OpenClaw Enterprise. Tools: only what Cedar allows."),
    dict(key="plan-safe", runner="oce", output="json", max_output_tokens=4000, timeout_s=600, max_tool_calls=30,
         max_concurrent=2, description="Task proposals and plans through OpenClaw Enterprise. Structured output."),
    dict(key="code-sandboxed", runner="codex", sandbox="workspace-write", approval="every-write", network="off",
         reasoning_effort="medium", max_output_tokens=8000, timeout_s=1800, max_tool_calls=60, max_concurrent=1,
         description="Codex app-server in a per-run sandbox container (any language). Writes ask a person first."),
    # R91: the control API's defaults. Many runs at once, and nobody is there to approve: the sandbox is the limit.
    dict(key="ask-default", runner="oce", output="text", max_output_tokens=8000, timeout_s=900, max_tool_calls=60,
         max_concurrent=20, description="Agents of control namespaces, through OpenClaw Enterprise."),
    dict(key="code-auto", runner="codex", sandbox="workspace-write", approval="never", network="off", model="",
         reasoning_effort="medium", max_output_tokens=8000, timeout_s=3600, max_tool_calls=200, max_concurrent=20,
         description="Codex tasks of control namespaces: writes only in the checkout, commands have no network."),
]  # fmt: skip

SKILLS = [
    dict(key="task-breakdown", name="Task breakdown", description="Split an issue into small, testable tasks.",
         body="Split the issue into 2-8 tasks. Each task: one clear outcome, verb first, doable in under a day. "
              "No duplicates of existing tasks. Add testing or verification as its own task when useful."),
    dict(key="estimation", name="Estimation", description="Pick an estimate from the team scale.",
         body="Use only values from the team's estimate scale. Small and clear = lowest value. Unknowns raise it."),
    dict(key="code-review", name="Code review", description="Review a change for bugs first, style last.",
         body="Look for wrong behaviour, missing checks, unsafe input and missing tests. Quote file:line. "
              "Say what to change, not only what is wrong."),
    dict(key="agent-design", name="Agent design", description="Design a focused agent for a team.",
         body="One agent, one job. Give it a clear role, 2-4 goals, concrete do/don't rules and an output format. "
              "Pick the smallest harness that works: chat-safe, plan-safe, or code-sandboxed for real code work."),
]  # fmt: skip


async def seed() -> None:
    """Add the harness profiles and skills that are missing. It never creates an agent (R89)."""
    added: list[str] = []
    async with Session() as db:
        for h in HARNESS:
            if await db.get(HarnessProfile, h["key"]) is None:
                db.add(HarnessProfile(**h))
                added.append(h["key"])
        for s in SKILLS:
            if await db.get(Skill, s["key"]) is None:
                db.add(Skill(version=1, **s))
                added.append(s["key"])
        await db.commit()
    if added:
        log.info("seeded harness profiles and skills: %s", ", ".join(added))
