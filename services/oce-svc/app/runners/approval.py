"""Ask a person before a chat run changes something (R82, "Ask before actions").

A chat run carries `input.approval`: "ask" or "auto" (work-svc sends it; older callers send none = no asking).
With "ask", every tool in ASK_FIRST waits for Accept / Decline: an `approvals` row (kind `tool`), the
`approval.needed` event ({approval_id, kind, tool, summary, arguments}), then `runs.approve` from work-svc.
"acceptForSession" accepts that tool for the rest of the run. With "auto" the call goes ahead, still inside Cedar:
the run only has the tools Cedar allows the agent (features/tools.available) and work-svc checks every call again
with the run token. A decline, a stop or the timeout (`APPROVAL_TIMEOUT_S`) refuses the call; the model is told so.
A pause of an OCE run closes the approval too (`Paused`), but refuses nothing: the call is gated again after resume.
"""

import asyncio
import contextlib
import json
import uuid
from datetime import UTC, datetime

from ..config import settings
from ..db import Session
from ..features import notices, platform_tools
from ..models import Approval
from ..utils import events
from .base import Paused, RunContext, Stopped

ASK_FIRST = {
    "issues_comment",
    "artifacts_save",
    *platform_tools.WRITES,  # create / change teams, projects, issues, tasks (R86)
}  # tools that change shared work (proposals wait for a person anyway)
ACCEPT = ("accept", "acceptForSession")
TELL_AGAIN_S = 1.0  # Redis is away: the person has not heard of the approval yet


def summary(tool: str, args: dict) -> str:
    """One line a person can decide on."""
    if tool == "issues_comment":
        return f"Post a comment on the issue: “{str(args.get('body') or '')[:240]}”"
    if tool == "artifacts_save":
        return f"Save “{str(args.get('title') or 'an output')[:120]}” ({args.get('kind') or 'report'}) on the issue"
    if tool in platform_tools.WRITES:
        return platform_tools.summary(tool, args)
    return f"Run {tool}"


def parse(args: dict | str | None) -> dict:
    if isinstance(args, str):
        try:
            args = json.loads(args or "{}")
        except json.JSONDecodeError:
            return {}
    return args if isinstance(args, dict) else {}


async def gate(ctx: RunContext, tool: str, args: dict | str | None) -> str | None:
    """None: no approval needed. Else the decision (accept, acceptForSession, decline, cancel)."""
    if (ctx.input or {}).get("approval") != "ask" or tool not in ASK_FIRST or tool in ctx.approved_tools:
        return None
    a = parse(args)
    request = {"tool": tool, "arguments": ctx.redactor.value(a)}
    decision = await ask(ctx, "tool", request, summary(tool, a))
    if decision == "acceptForSession":
        ctx.approved_tools.add(tool)
    return decision


async def _decided(ctx: RunContext, row_id, aid: str, decision: str) -> None:
    """Close the approval: the row is `decided` and the people watching the run are told."""
    async with Session() as db:
        row = await db.get(Approval, row_id)
        row.status, row.decision, row.decided_at = "decided", decision, datetime.now(UTC)
        await db.commit()
    await ctx.emit("approval.resolved", {"approval_id": aid, "decision": decision})


async def ask(ctx: RunContext, kind: str, request: dict, text: str) -> str:
    """Store the approval, wait for a person (or a stop / the timeout), record the decision. A run that ends
    while it waits here (the harness timeout, a shutdown) closes the approval as `cancel` first: a card of a run
    that is over must not stay open."""
    if ctx.control.pausing:
        raise Paused
    async with Session() as db:
        row = Approval(run_id=ctx.run_id, kind=kind, request={**request, "summary": text})
        db.add(row)
        if ctx.space is not None:  # R92: a person can be told in a channel
            await db.flush()
            await notices.approval_needed(db, ctx, str(row.id), kind, text)
        await db.commit()
        row_id, aid = row.id, str(row.id)
    notices.wake()
    waiter = stop = None
    try:
        waiter = asyncio.create_task(ctx.control.wait_approval(aid, settings().approval_timeout_s))
        stop = asyncio.create_task(ctx.control.stopped.wait())
        # the waiter registers first: no answer can arrive before anyone listens, and the end of another approval
        # cannot set the run back to `running` any more (RunContext.set_status)
        await asyncio.sleep(0)
        await ctx.set_status("waiting")
        needed = {"approval_id": aid, "kind": kind, "summary": text, **request}
        while await ctx.emit("approval.needed", needed) is False:
            if waiter.done() or stop.done():
                break
            await asyncio.sleep(TELL_AGAIN_S)
        if group := (ctx.trigger or {}).get(
            "task_group"
        ):  # who follows the group need not follow each run (R91)
            about = {"task": ctx.trigger.get("task"), "run_id": str(ctx.run_id), "approval_id": aid, "kind": kind, "summary": text}  # fmt: skip
            await events.emit(uuid.UUID(str(group)), "task.approval_needed", about, ctx.redactor)
        done, _ = await asyncio.wait({waiter, stop}, return_when=asyncio.FIRST_COMPLETED)
    except BaseException:  # the run ends here (timed out or cancelled): nobody can answer this card any more
        for t in (waiter, stop):
            if t is not None and not t.done():
                t.cancel()
        with contextlib.suppress(Exception):  # the run's own end is the error that goes on
            await asyncio.shield(_decided(ctx, row_id, aid, "cancel"))
        raise
    stopped = waiter not in done
    for t in (waiter, stop):
        if not t.done():
            t.cancel()
    decision = "cancel" if stopped else waiter.result()
    if paused := decision == "paused":
        decision = "cancel"
    elif decision not in (*ACCEPT, "decline", "cancel"):
        decision = "decline"
    await _decided(ctx, row_id, aid, decision)
    if stopped:
        raise Stopped("stopped by user")
    if paused:
        raise Paused
    await ctx.set_status("running")
    return decision
