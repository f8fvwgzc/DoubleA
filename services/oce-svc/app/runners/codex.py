"""Codex runner: code runs in a per-run sandbox container (R44/R54, docs/codex.md, docs/runs.md#code-runs).

1. Clone the repo on the host into <runs>/<id>/repo (token stays here), write <runs>/<id>/.codex/config.toml.
2. `docker run -i --rm` the sandbox image with only that folder mounted → `codex app-server` over stdio.
3. initialize → login (workspace OpenAI key) → thread/start (prompt layers 1–6) → turn/start (layer 7).
4. Stream every item to the run's events; answer approvals with a person's decision.
5. Live control: stop = interrupt + kill; pause = interrupt, keep the thread; resume = new turn; message =
   `turn/steer` while a turn runs, else the next turn's input.
6. Commit, push `agent/<key>/<issue>`, open the PR; save it as an artifact through work-svc.

Task threads (R87): a run with `trigger.thread` (a task or issue id) works in <runs>/threads/<ws>/<thread>, which
outlives the run: the clone, its branch and Codex's session files stay, and the next run on that thread resumes the
same Codex thread (`thread/resume`) with only the person's message. The PR is reused.
"""

import asyncio
import contextlib
import json
import logging
import os
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from ..config import settings
from ..db import Session
from ..models import Approval, Run
from ..utils import clients
from . import repo as git_repo
from .appserver import AppServer, AppServerError
from .base import RunContext, Stopped

log = logging.getLogger("oce.codex")
APPROVAL = {"every-write": "untrusted", "on-request": "on-request", "never": "never"}
CAP = 20_000


def command(run_id: str, run_dir: Path) -> list[str]:
    s = settings()
    if s.codex_cmd:  # tests / k8s: JSON list with {run} {dir} {image}
        return [a.format(run=run_id, dir=run_dir, image=s.sandbox_image) for a in json.loads(s.codex_cmd)]
    return [
        "docker", "run", "-i", "--rm", "--name", f"oce-run-{run_id}",
        "--add-host", "host.docker.internal:host-gateway",
        "--cpus", s.sandbox_cpus, "--memory", s.sandbox_memory, "--pids-limit", "1024",
        # The container is the outer wall; Codex's bubblewrap sandbox is the inner one (writes only in the repo,
        # network per harness). No capabilities, read-only image, seccomp = Docker default + user namespaces.
        "--security-opt", "no-new-privileges", "--cap-drop", "ALL", "--security-opt", f"seccomp={s.seccomp_path}",
        "--read-only", "--tmpfs", "/tmp", "--tmpfs", "/home/agent:uid=1000,gid=1000,mode=0755",
        "-e", "CODEX_HOME=/work/.codex", "-e", "DOUBLEA_MCP_KEY",
        "-v", f"{run_dir}:/work", "-w", "/work/repo", s.sandbox_image, "codex", "app-server",
    ]  # fmt: skip


def write_config(run_dir: Path, base_url: str | None = None) -> None:
    home = run_dir / ".codex"
    home.mkdir(parents=True, exist_ok=True)
    # Codex 0.177 reads the base URL from config only (the OPENAI_BASE_URL env is ignored): checked 2026-12-17
    base = f"openai_base_url = {json.dumps(base_url)}\n" if base_url else ""
    (home / "config.toml").write_text(
        "# Written by oce-svc per run. The bridge key comes from env DOUBLEA_MCP_KEY.\n"
        "# The OpenAI key is held in memory only (never auth.json on the thread folder).\n"
        'cli_auth_credentials_store = "ephemeral"\n'
        "# Web search goes through the DoubleA web_search tool (Cedar, run events), not Codex's own (R87).\n"
        'web_search = "disabled"\n' + base + "\n"
        "[mcp_servers.doublea]\n"
        f'url = "{settings().oce_mcp_url}"\n'
        'bearer_token_env_var = "DOUBLEA_MCP_KEY"\n'
    )


def sandbox_policy(h: dict) -> dict:
    if h.get("sandbox") == "read-only":
        return {"type": "readOnly"}
    return {
        "type": "workspaceWrite",
        "writableRoots": ["/work/repo"],
        "networkAccess": h.get("network") == "on",
    }


def thread_key(ctx: RunContext) -> str | None:
    """The task or issue whose Codex thread this run continues (R87); None = a one-off run."""
    raw = (ctx.trigger or {}).get("thread")
    try:
        return str(uuid.UUID(str(raw))) if raw else None
    except ValueError:
        return None


def run_dir_for(ctx: RunContext) -> Path:
    key, s = thread_key(ctx), settings()
    if key:
        return s.runs_dir / "threads" / str(uuid.UUID(str(ctx.workspace_id))) / key
    return s.runs_dir / str(ctx.run_id)


async def previous_thread(ctx: RunContext, key: str) -> str | None:
    """The Codex thread id of the last run on this task thread, if its session files are still here."""
    async with Session() as db:
        return await db.scalar(
            select(Run.thread_id)
            .where(Run.workspace_id == uuid.UUID(str(ctx.workspace_id)), Run.kind == "code",
                   Run.trigger["thread"].as_string() == key, Run.thread_id.is_not(None), Run.id != ctx.run_id)
            .order_by(Run.created_at.desc())
            .limit(1)
        )  # fmt: skip


class CodexRun:
    def __init__(self, ctx: RunContext):
        self.ctx, self.h = ctx, ctx.harness
        self.turn_id: str | None = None
        self.turn_done = asyncio.Event()
        self.turn_status = "completed"
        self.turn_error: str | None = None
        self.paused = False
        self.queued: list[str] = []
        self.server: AppServer | None = None

    # ---------- stream → events ----------
    async def on_notify(self, method: str, p: dict) -> None:
        emit, item = self.ctx.emit, p.get("item") or {}
        match method:
            case "item/agentMessage/delta":
                self.ctx.output.append(p.get("delta", ""))
                await emit("delta", {"text": p.get("delta", ""), "item_id": p.get("itemId")})
            case "item/commandExecution/outputDelta":
                await emit("command.output", {"item_id": p.get("itemId"), "text": p.get("delta", "")})
            case "item/started" | "item/completed":
                await self._item(method.endswith("completed"), item)
            case "turn/started":
                self.turn_id = (p.get("turn") or {}).get("id") or self.turn_id
                await emit("turn.started", {"turn_id": self.turn_id})
            case "turn/completed":
                turn = p.get("turn") or {}
                self.turn_status = turn.get("status", "completed")
                self.turn_error = ((turn.get("error") or {}).get("message")) if turn.get("error") else None
                await emit("turn.finished", {"turn_id": turn.get("id"), "status": self.turn_status,
                                             "error": self.turn_error})  # fmt: skip
                self.turn_done.set()
            case "turn/diff/updated":
                await emit("diff", {"diff": str(p.get("diff", ""))[-CAP:]})
            case "thread/tokenUsage/updated":
                await emit("usage", {k: v for k, v in p.items() if k != "threadId"})
            case "error":
                err = p.get("error") or {}
                await emit("error", {"message": err.get("message"), "will_retry": p.get("willRetry")})

    async def _item(self, done: bool, it: dict) -> None:
        t, iid, emit = it.get("type"), it.get("id"), self.ctx.emit
        state = it.get("status") or ("completed" if done else "started")
        if t == "agentMessage" and done:
            await emit("message", {"item_id": iid, "text": it.get("text", "")})
        elif t == "commandExecution":
            await emit("command", {"item_id": iid, "command": it.get("command"), "cwd": it.get("cwd"),
                                   "status": state, "exit_code": it.get("exitCode"),
                                   "output": (it.get("aggregatedOutput") or "")[-4000:] if done else None})  # fmt: skip
        elif t == "fileChange":
            changes = [{"path": c.get("path"), "kind": c.get("kind"), "diff": (c.get("diff") or "")[-CAP:] if done else None}
                       for c in it.get("changes") or []]  # fmt: skip
            await emit("file_change", {"item_id": iid, "status": state, "changes": changes})
        elif t == "mcpToolCall":
            await emit("tool.result" if done else "tool.call",
                       {"item_id": iid, "name": it.get("tool"), "arguments": it.get("arguments"),
                        "ok": done and not it.get("error"), "result": it.get("result") or it.get("error")})  # fmt: skip
        elif t == "reasoning" and done:
            summary = it.get("summary")
            if summary:
                await emit("reasoning", {"item_id": iid, "summary": summary})

    # ---------- approvals (server → client requests) ----------
    async def on_request(self, method: str, p: dict) -> dict:
        kinds = {
            "item/commandExecution/requestApproval": "command",
            "item/fileChange/requestApproval": "file_change",
        }
        if method not in kinds:
            raise AppServerError(-32601, f"{method} is not supported by DoubleA")
        req = {k: p.get(k) for k in ("itemId", "turnId", "reason", "command", "cwd", "grantRoot")}
        async with Session() as db:
            row = Approval(run_id=self.ctx.run_id, kind=kinds[method], request=self.ctx.redactor.value(req))
            db.add(row)
            await db.commit()
            aid = str(row.id)
        await self.ctx.set_status("waiting")
        await self.ctx.emit("approval.needed", {"approval_id": aid, "kind": kinds[method], **req})
        decision = await self.ctx.control.wait_approval(aid, settings().approval_timeout_s)
        if decision not in ("accept", "acceptForSession", "decline", "cancel"):
            decision = "decline"
        async with Session() as db:
            row = await db.get(Approval, row.id)
            row.status, row.decision, row.decided_at = "decided", decision, datetime.now(UTC)
            await db.commit()
        await self.ctx.emit("approval.resolved", {"approval_id": aid, "decision": decision})
        await self.ctx.set_status("paused" if self.paused else "running")
        return {"decision": decision}

    # ---------- turns + live control ----------
    async def start_turn(self, text: str) -> None:
        self.turn_done.clear()
        res = await self.server.request("turn/start", {
            "threadId": self.ctx.thread_id, "input": [{"type": "text", "text": text}],
            "sandboxPolicy": sandbox_policy(self.h), "effort": self.ctx.route.effort if self.ctx.route else self.h.get("reasoning_effort", "medium"),
        })  # fmt: skip
        self.turn_id = (res.get("turn") or {}).get("id")

    async def interrupt(self) -> None:
        if self.turn_id and not self.turn_done.is_set():
            with contextlib.suppress(AppServerError, TimeoutError):
                await self.server.request(
                    "turn/interrupt", {"threadId": self.ctx.thread_id, "turnId": self.turn_id}, 15
                )
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.turn_done.wait(), 15)

    async def on_control(self, msg: dict) -> None:
        t, ctx = msg["type"], self.ctx
        if t == "stop":
            await self.interrupt()
            raise Stopped("stopped by user")
        if t == "pause" and not self.paused:
            self.paused = True
            await self.interrupt()
            await ctx.set_status("paused")
            await ctx.emit("run.paused", {"by": msg.get("by")})
        elif t == "resume" and self.paused:
            self.paused = False
            await ctx.set_status("running")
            await ctx.emit("run.resumed", {"by": msg.get("by")})
            text = "\n\n".join(self.queued) or "Continue where you stopped."
            self.queued.clear()
            await self.start_turn(text)
        elif t == "message":
            text = msg.get("text", "")
            await ctx.emit("user.message", {"text": text, "by": msg.get("by")})
            if not self.paused and self.turn_id and not self.turn_done.is_set():
                try:
                    await self.server.request("turn/steer", {"threadId": ctx.thread_id, "expectedTurnId": self.turn_id,
                                                             "input": [{"type": "text", "text": text}]})  # fmt: skip
                    return
                except AppServerError:
                    pass  # the turn just ended: run it as the next turn
            self.queued.append(text)

    async def loop(self) -> None:
        """Until a turn completes with nothing queued and the run is not paused."""
        while True:
            if not self.paused and self.turn_done.is_set():
                if self.turn_status == "failed":
                    raise RuntimeError(self.turn_error or "codex turn failed")
                if self.turn_status == "interrupted":
                    raise Stopped("turn was interrupted")
                if not self.queued:
                    return
                text = "\n\n".join(self.queued)
                self.queued.clear()
                await self.start_turn(text)
                continue
            ctl = asyncio.create_task(self.ctx.control.queue.get())
            waits = {ctl, asyncio.create_task(self.server.closed.wait())}
            if not self.paused:
                waits.add(asyncio.create_task(self.turn_done.wait()))
            done, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
            for p in pending:
                p.cancel()
            if ctl in done:
                await self.on_control(ctl.result())
            elif self.server.closed.is_set() and not self.turn_done.is_set():
                raise RuntimeError("sandbox exited: " + " | ".join(list(self.server.stderr)[-5:]))


async def execute(ctx: RunContext) -> None:
    h, rid, thread = ctx.harness, str(ctx.run_id), thread_key(ctx)
    run_dir = run_dir_for(ctx)
    gh = ctx.secrets.get("github")
    label = ctx.trigger.get("thread_label") or ctx.trigger.get("issue_identifier")
    info = await git_repo.prepare(
        run_dir, gh, git_repo.branch_name(ctx.agent["key"], label, rid), ctx.redactor
    )
    prev = await previous_thread(ctx, thread) if thread and info.get("reused") else None
    await ctx.emit("workspace.ready", {"branch": info["branch"], "base": info["base"], "repo": (gh or {}).get("repo"),
                                       "thread": thread, "reused": bool(info.get("reused"))})  # fmt: skip
    custom = ctx.route and ctx.route.base_url.rstrip("/") != "https://api.openai.com/v1"
    write_config(run_dir, ctx.route.base_url if custom else None)
    run = CodexRun(ctx)
    env = {**os.environ, "DOUBLEA_MCP_KEY": ctx.secrets["mcp_key"]}
    run.server = AppServer(command(rid, run_dir), env, run.on_notify, run.on_request)
    await run.server.start()
    try:
        await run.server.request("initialize", {"clientInfo": {"name": "doublea_oce", "title": "DoubleA oce-svc",
                                                               "version": "0.2.0"}}, 60)  # fmt: skip
        await run.server.notify("initialized", {})
        if api_key := (ctx.route.api_key if ctx.route else None):
            await run.server.request("account/login/start", {"type": "apiKey", "apiKey": api_key}, 60)
        model = ctx.route.model if ctx.route else (h.get("model") or "").removeprefix("openai/") or None
        common = {"cwd": "/work/repo", "model": model, "approvalPolicy": APPROVAL.get(h.get("approval"), "untrusted"),
                  "sandbox": h.get("sandbox") or "workspace-write", "developerInstructions": ctx.prompt.system}  # fmt: skip
        th = None
        if prev:
            try:
                th = await run.server.request("thread/resume", {"threadId": prev, **common}, 60)
            except AppServerError as e:  # session files gone or unreadable: a new thread on the same branch
                await ctx.emit(
                    "error", {"message": f"could not resume the Codex thread, starting a new one: {e}"}
                )
        if th is None:
            th = await run.server.request(
                "thread/start", {**common, "ephemeral": thread is None, "serviceName": "doublea"}
            )
        ctx.thread_id = (th.get("thread") or {}).get("id")
        resumed = prev is not None and ctx.thread_id == prev
        await ctx.emit("thread.started", {"thread_id": ctx.thread_id, "model": model, "resumed": resumed})
        if thread:
            ctx.result["thread"] = {
                "key": thread,
                "thread_id": ctx.thread_id,
                "branch": info["branch"],
                "resumed": resumed,
            }
        # A resumed thread already holds the task: send only what the person said now
        await run.start_turn(
            str(ctx.input.get("message") or ctx.prompt.input) if resumed else ctx.prompt.input
        )
        await run.loop()
    finally:
        await run.server.close()
        await _kill(rid)
    await _deliver(ctx, run_dir, gh, info)


async def _kill(rid: str) -> None:
    if settings().codex_cmd:
        return
    with contextlib.suppress(Exception):
        p = await asyncio.create_subprocess_exec("docker", "rm", "-f", f"oce-run-{rid}",
                                                 stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)  # fmt: skip
        await p.wait()


async def _deliver(ctx: RunContext, run_dir: Path, gh: dict | None, info: dict) -> None:
    title = (ctx.input.get("title") or ctx.trigger.get("issue_identifier") or "Agent change")[:200]
    body = (
        f"{ctx.text.strip()[:6000]}\n\n---\nOpened by DoubleA agent `{ctx.agent['key']}` (run {ctx.run_id})."
    )
    author = (ctx.agent.get("name") or ctx.agent["key"], f"{ctx.agent['key']}@agents.doublea.local")
    out = await git_repo.finish(run_dir, gh, info, title, body, author, ctx.redactor)
    ctx.result["git"] = {k: v for k, v in out.items() if k != "patch"}
    if not out.get("changed"):
        return
    issue_id = ctx.trigger.get("issue_id")
    if out.get("pull_request"):
        ctx.result["pull_request"] = out["pull_request"]
        await ctx.emit(
            "artifact", {"kind": "pull_request", "url": out["pull_request"], "branch": info["branch"]}
        )
    if issue_id:
        art = (
            {"kind": "pull_request", "title": f"PR: {title}", "body": out["pull_request"]}
            if out.get("pull_request")
            else {"kind": "patch", "title": f"Patch: {title}", "body": out.get("patch", "")}
        )
        try:
            saved = await clients.as_agent("artifacts.create", ctx.tool_ctx.run_token, run_id=str(ctx.run_id),
                                           issue_id=issue_id, **art)  # fmt: skip
            await ctx.emit(
                "artifact", {"kind": art["kind"], "id": (saved or {}).get("id"), "title": art["title"]}
            )
        except Exception as e:  # noqa: BLE001  (the PR exists; the artifact is a convenience)
            await ctx.emit("error", {"message": f"could not save artifact: {e}"})
