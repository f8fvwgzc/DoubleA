"""Codex runner: code runs in a per-run sandbox container (R44/R54, docs/codex.md, docs/runs.md#code-runs).

1. Clone the repo on the host into <runs>/<id>/repo (token stays here), write <runs>/<id>/.codex/config.toml.
2. Start the sandbox with only that folder (runners/sandbox.py: container or Pod) → `codex app-server` over stdio.
3. initialize → login (workspace OpenAI key) → thread/start (prompt layers 1–6) → turn/start (layer 7).
4. Stream every item to the run's events; answer approvals with a person's decision.
5. Live control: stop = interrupt + kill; pause = interrupt, keep the thread; resume = new turn; message =
   `turn/steer` while a turn runs, else the next turn's input. An interrupt also closes the open approvals.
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
import shutil
import uuid
from pathlib import Path

from sqlalchemy import select

from ..config import settings
from ..db import Session
from ..features import authz
from ..models import Run
from ..utils import clients, spaces
from . import approval, codex_plugins, disk, sandbox, workspace
from . import repo as git_repo
from .appserver import AppServer, AppServerError
from .base import RunContext, Stopped

log = logging.getLogger("oce.codex")
APPROVAL = {"every-write": "untrusted", "on-request": "on-request", "never": "never"}
CAP = 20_000
OUTPUT_CAP, OUTPUT_MAX = 4_000, 2_000_000  # characters of command output: at once, and of a run
DIFF_EVERY_S = 1.0


def provider(base_url: str) -> str:
    """An own model provider for an address that is not OpenAI's. With `openai_base_url` Codex first tries a
    WebSocket, five times, and most gateways (and our model proxy) have none: 8 s lost per session."""
    return (f'model_provider = "oce"\n[model_providers.oce]\nname = "OpenAI"\nbase_url = {json.dumps(base_url)}\n'
            'wire_api = "responses"\nrequires_openai_auth = true\nsupports_websockets = false\n')  # fmt: skip


def write_config(run_dir: Path, base_url: str | None = None, own_provider: bool = False) -> None:
    home = run_dir / ".codex"
    home.mkdir(parents=True, exist_ok=True)
    fresh = home / f".config-{uuid.uuid4().hex}"
    # Codex 0.177 reads the base URL from config only (the OPENAI_BASE_URL env is ignored): checked 2026-12-17
    base = f"openai_base_url = {json.dumps(base_url)}\n" if base_url else ""
    if base_url and own_provider:
        base = provider(base_url)
    fresh.write_text(
        "# Written by oce-svc per run. The bridge key comes from env DOUBLEA_MCP_KEY.\n"
        "# The OpenAI key is held in memory only (never auth.json on the thread folder).\n"
        'cli_auth_credentials_store = "ephemeral"\n'
        "# Web search goes through the DoubleA web_search tool (Cedar, run events), not Codex's own (R87).\n"
        'web_search = "disabled"\n' + base + "\n"
        "[mcp_servers.doublea]\n"
        f'url = "{settings().oce_mcp_url}"\n'
        'bearer_token_env_var = "DOUBLEA_MCP_KEY"\n'
        f"tool_timeout_sec = {settings().approval_timeout_s + 120}\n"  # a call can wait for a person's approval
        # /mcp checks every call itself (the agent's tools, Cedar or authz-svc, a person when one must be asked).
        # Without this Codex refuses them all when the approval policy is `never` (checked 2026-12-20)
        'default_tools_approval_mode = "approve"\n'
    )
    # replaced, never written through: an agent may have put a link there in an earlier run on this thread
    os.replace(fresh, home / "config.toml")
    # nor may it have left rules there: Codex runs what they allow without asking
    old = home / f".rules-{uuid.uuid4().hex}"
    with contextlib.suppress(FileNotFoundError):
        os.replace(home / "rules", old)
        shutil.rmtree(old, ignore_errors=True)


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


def worked(it: dict) -> bool:
    """Did this tool call do what it should? Codex calls a refusal of our tools a success: they say it as
    `{"error": …}` in the text."""
    if it.get("error") or it.get("status") == "failed":
        return False
    try:
        said = json.loads(it["result"]["content"][0]["text"])
    except KeyError, IndexError, TypeError, ValueError:
        return True
    return not (isinstance(said, dict) and said.get("error"))


class CodexRun:
    def __init__(self, ctx: RunContext):
        self.ctx, self.h = ctx, ctx.harness
        self.turn_id: str | None = None
        self.turn_done = asyncio.Event()
        self.turn_status = "completed"
        self.turn_error: str | None = None
        self.paused = False
        self.queued: list[str] = []
        self.shown = 0  # characters of command output that were sent live
        self.diff_at = 0.0
        self.diff: str | None = None  # not sent yet
        self.server: AppServer | None = None
        self.box: sandbox.Docker | None = None
        self._set_status, ctx.set_status = ctx.set_status, self.set_status  # approval.ask sets it too

    async def set_status(self, status: str) -> None:
        """A paused run is not `running` again because an approval was closed, only when a person resumes it."""
        await self._set_status("paused" if self.paused and status == "running" else status)

    # ---------- stream → events ----------
    async def on_notify(self, method: str, p: dict) -> None:
        emit, item = self.ctx.emit, p.get("item") or {}
        match method:
            case "item/agentMessage/delta":
                self.ctx.output.append(p.get("delta", ""))
                await emit("delta", {"text": p.get("delta", ""), "item_id": p.get("itemId")})
            case "item/commandExecution/outputDelta":
                await self._output(p.get("itemId"), str(p.get("delta") or ""))
            case "item/started" | "item/completed":
                await self._item(method.endswith("completed"), item)
            case "turn/started":
                self.turn_id = (p.get("turn") or {}).get("id") or self.turn_id
                await emit("turn.started", {"turn_id": self.turn_id})
            case "turn/completed":
                turn = p.get("turn") or {}
                self.turn_status = turn.get("status", "completed")
                self.turn_error = ((turn.get("error") or {}).get("message")) if turn.get("error") else None
                try:
                    await self._last_diff()
                    await emit("turn.finished", {"turn_id": turn.get("id"), "status": self.turn_status,
                                                 "error": self.turn_error})  # fmt: skip
                finally:  # the work is done, also when its event could not be written
                    self.turn_done.set()
            case "turn/diff/updated":
                self.diff = str(p.get("diff", ""))[-CAP:]
                if (now := asyncio.get_running_loop().time()) - self.diff_at > DIFF_EVERY_S:
                    self.diff_at = now
                    await self._last_diff()
            case "thread/tokenUsage/updated":
                await emit("usage", {k: v for k, v in p.items() if k != "threadId"})
            case "error":
                err = p.get("error") or {}
                await emit("error", {"message": err.get("message"), "will_retry": p.get("willRetry")})

    async def _output(self, item_id: str | None, text: str) -> None:
        """What a command prints, live: Redis holds it for all runs, and `yes` prints a gigabyte a minute. The `command`
        event has the end of it."""
        for at in range(0, len(text), OUTPUT_CAP):
            if self.shown > OUTPUT_MAX:
                return
            part = text[at : at + OUTPUT_CAP]
            self.shown += len(part)
            if self.shown > OUTPUT_MAX:
                part = "\n… (no more command output of this run is shown live)\n"
            await self.ctx.emit("command.output", {"item_id": item_id, "text": part})

    async def _last_diff(self) -> None:
        """The newest diff, when it was not sent yet."""
        diff, self.diff = self.diff, None
        if diff is not None:
            await self.ctx.emit("diff", {"diff": diff})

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
                        "ok": done and worked(it), "result": it.get("result") or it.get("error")})  # fmt: skip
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
        req = self.ctx.redactor.value(req)
        if self.ctx.space is not None:  # a control namespace's authz-svc decides first (R91)
            said = await authz.codex_decision(self.ctx.space, self.ctx, kinds[method], req)
            if said:
                await self.ctx.emit(
                    "approval.resolved", {"kind": kinds[method], "decision": said, "by": "authz-svc"}
                )
                return {"decision": said}
        if self.paused:  # the turn was interrupted in the meantime: nobody needs to decide
            return {"decision": "cancel"}
        try:
            text = str(req["command"] or req["reason"] or "Change files")[:240]
            decision = await approval.ask(self.ctx, kinds[method], req, text)
        except Stopped:  # the loop ends the run; Codex still gets an answer
            return {"decision": "cancel"}
        return {"decision": decision}

    # ---------- turns + live control ----------
    async def start_turn(self, text: str) -> None:
        self.turn_done.clear()
        res = await self.server.request("turn/start", {
            "threadId": self.ctx.thread_id, "input": [{"type": "text", "text": text}],
            "sandboxPolicy": self.box.policy(), "effort": self.ctx.route.effort if self.ctx.route else self.h.get("reasoning_effort", "medium"),
        })  # fmt: skip
        self.turn_id = (res.get("turn") or {}).get("id")

    async def interrupt(self) -> None:
        if self.turn_id and not self.turn_done.is_set():
            with contextlib.suppress(AppServerError, TimeoutError):
                await self.server.request(
                    "turn/interrupt", {"threadId": self.ctx.thread_id, "turnId": self.turn_id}, 15
                )
            self.close_approvals()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.turn_done.wait(), 15)

    def close_approvals(self) -> None:
        """Nobody needs the answers for an interrupted turn any more: its commands and tool calls (/mcp) are over."""
        for answer in self.ctx.control.approvals.values():
            if not answer.done():
                answer.set_result("cancel")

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
            self.close_approvals()  # one that opened while the turn was interrupted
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
            elif self.server.closed.is_set() and (self.paused or not self.turn_done.is_set()):
                raise RuntimeError("sandbox exited: " + " | ".join(list(self.server.stderr)[-5:]))


RULES = ("rules", "config.toml", "hooks", "hooks.json")


def own_rules(ctx: RunContext, repo: Path) -> None:
    """Codex trusts the project: its .codex may allow commands and start servers that nobody is asked about. Not next to
    an approval that a namespace set. Codex has no switch for this part alone (checked with 0.160)."""
    if ctx.space is None or APPROVAL.get(ctx.harness.get("approval"), "untrusted") == "never":
        return
    own = repo / ".codex"
    if own.is_symlink() or any(os.path.lexists(own / n) for n in RULES):
        raise RuntimeError(f"the repository has a .codex folder with {', '.join(RULES)}: Codex would follow it without asking "
                           "anybody. Remove it, or use a sandbox with approval never")  # fmt: skip


async def _prepare(ctx: RunContext, run_dir: Path, gh: dict | None) -> dict:
    """The checkout: a control namespace's task (R91, runners/workspace.py), or a DoubleA task."""
    label = ctx.trigger.get("thread_label") or ctx.trigger.get("issue_identifier")
    key = ctx.agent["key"] if ctx.space is None else spaces.shown(ctx.space.id, ctx.agent["key"])
    branch = git_repo.branch_name(key, label, str(ctx.run_id))
    if ctx.space is not None:
        return await workspace.prepare(ctx, run_dir, gh, branch)
    return await git_repo.prepare(run_dir, gh, branch, ctx.redactor)


async def _open_thread(ctx: RunContext, run: CodexRun, prev: str | None, thread: str | None) -> bool:
    """Resume the task's Codex session, or start one → was it resumed."""
    h = ctx.harness
    model = ctx.route.model if ctx.route else (h.get("model") or "").removeprefix("openai/") or None
    asks = run.box.approval(APPROVAL.get(h.get("approval"), "untrusted"))
    # `config`: the repository's own .codex/config.toml goes before the run's, and may turn Codex's search on
    common = {"cwd": "/work/repo", "model": model, "approvalPolicy": asks,
              "sandbox": run.box.mode(), "developerInstructions": ctx.prompt.system,
              "config": {"web_search": "disabled"}}  # fmt: skip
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
    return resumed


async def execute(ctx: RunContext) -> None:
    rid, thread, run_dir = str(ctx.run_id), thread_key(ctx), run_dir_for(ctx)
    gh = ctx.secrets.get("github")
    disk.room()
    info = await _prepare(ctx, run_dir, gh)
    prev = await previous_thread(ctx, thread) if thread and info.get("reused") else None
    await ctx.emit("workspace.ready", {"branch": info["branch"], "base": info["base"], "repo": (gh or {}).get("repo"),
                                       "thread": thread, "reused": bool(info.get("reused")),
                                       "conflicts": info.get("conflicts") or []})  # fmt: skip
    own_rules(ctx, run_dir / "repo")
    plugins = await codex_plugins.fetch(ctx, run_dir)
    run = CodexRun(ctx)
    run.box = sandbox.box(rid, run_dir, ctx.harness, ctx.secrets["mcp_key"])
    api_key = ctx.route.api_key if ctx.route else None
    custom = ctx.route and ctx.route.base_url.rstrip("/") != "https://api.openai.com/v1"
    base_url = ctx.route.base_url if custom else None
    if run.box.model_proxy and api_key:  # the sandbox gets the run's key, never the real one
        base_url, api_key = settings().model_proxy_url, ctx.secrets["mcp_key"]
    await asyncio.to_thread(write_config, run_dir, base_url, ctx.space is not None or run.box.model_proxy)
    try:
        env = {**os.environ, "DOUBLEA_MCP_KEY": ctx.secrets["mcp_key"]}
        run.server = AppServer(
            await ctx.control.unless_stopped(run.box.open()),
            env,
            run.on_notify,
            run.on_request,
            run.box.preamble,
        )
        await run.server.start()
        await run.server.request("initialize", {"clientInfo": {"name": "doublea_oce", "title": "DoubleA oce-svc",
                                                               "version": "0.2.0"}}, 60)  # fmt: skip
        await run.server.notify("initialized", {})
        if api_key:
            await run.server.request("account/login/start", {"type": "apiKey", "apiKey": api_key}, 60)
        await codex_plugins.install(ctx, run.server, plugins)
        resumed = await _open_thread(ctx, run, prev, thread)
        if thread:
            ctx.result["thread"] = {"key": thread, "thread_id": ctx.thread_id, "branch": info["branch"],
                                    "resumed": resumed}  # fmt: skip
        # A resumed thread already holds the task: send only what the person said now
        first = str(ctx.input.get("message") or ctx.prompt.input) if resumed else ctx.prompt.input
        # DoubleA on a person's computer: a checkout stays as long as its issue, and the disk is theirs
        limited = ctx.space is not None or disk.own_volume()
        most = await ctx.control.unless_stopped(disk.allowed(run_dir)) if limited else 0
        await run.start_turn(first + workspace.conflict_note(info.get("conflicts") or []))
        await disk.within(run_dir, most, run.loop())
    finally:
        if run.server is not None:
            await run.server.close()
        await run.box.close()
    await _deliver(ctx, run_dir, gh, info)


async def _deliver(ctx: RunContext, run_dir: Path, gh: dict | None, info: dict) -> None:
    title = (ctx.input.get("title") or ctx.trigger.get("issue_identifier") or "Agent change")[:200]
    body = (
        f"{ctx.text.strip()[:6000]}\n\n---\nOpened by DoubleA agent `{ctx.agent['key']}` (run {ctx.run_id})."
    )
    if ctx.space is not None:
        out = await workspace.finish(ctx, run_dir, gh, info, title, body)
        if "patch" in out:
            ctx.result["patch"] = out["patch"]
    else:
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
