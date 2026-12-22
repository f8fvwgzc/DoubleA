"""Execute one run (R35): load the agent, assemble the prompt, pick the runner, stream events, store the result.

Called by a scheduler worker that already holds the run's concurrency slot (app/scheduler.py).

The run is claimed first (queued → running, only if it is still queued) and its control channel is open before
anything slow starts, so a Stop during a deploy wait ends the run and a run canceled in the queue never starts.
Every later write of the status is conditional too: a run ends once. Its end is written also when Redis is away, and
tried again while Postgres is, because the work is done (a branch may be pushed).
Errors are redacted before they are logged, stored or sent as events.
"""

import asyncio
import contextlib
import json
import logging
import re
import secrets as pysecrets
import traceback
import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi.encoders import jsonable_encoder
from sqlalchemy import select, update

from ..config import settings
from ..db import Session
from ..models import ACTIVE, Agent, HarnessProfile, PromptVersion, Run, Skill, Space
from ..prompts.assemble import assemble
from ..runners import codex, oce
from ..runners.base import HOLD_MAX_S, Control, RunContext, Stopped
from ..utils import clients, models, occ_agents, spaces
from ..utils.events import Emitter
from ..utils.redact import MASK, Redactor
from ..utils.redis import k, redis
from . import authz, repositories
from . import tools as tool_bridge
lazy from . import notices, task_engine

log = logging.getLogger("oce.execute")
RUNNERS = {"oce": oce.execute, "codex": codex.execute}
LIVE: dict[str, RunContext] = {}  # runs executing in this instance; /mcp uses their tool context
# Expected refusals (OCE not reachable, no key or model, settings changing): one log line, no traceback
REFUSED = (oce.NotConnected, models.ModelError, models.ModelUnavailable)
END_PAUSES_S = (1, 2, 4, 8, 15, 30)  # between the tries to store the end of a run


def input_text(kind: str, inp: dict) -> str:
    """Layer 7: what the person (or trigger) asked."""
    if kind == "chat":
        return chat_text(inp)
    if kind == "propose":
        return "Propose tasks for this issue.\n\n" + json.dumps(
            inp.get("issue") or {}, ensure_ascii=False, indent=1
        )
    parts = [f"# {inp.get('title') or 'Task'}", str(inp.get("description") or "")]
    if inp.get("issue"):
        parts.append("## Issue\n" + json.dumps(inp["issue"], ensure_ascii=False, indent=1))
    if inp.get("message"):
        parts.append("## Request\n" + str(inp["message"]))
    return "\n\n".join(p for p in parts if p.strip())


def chat_text(inp: dict) -> str:
    """A chat turn (R82): the message, then what it is about (scope, issue, task) and the attached files."""
    parts = [str(inp.get("message") or "")]
    about = {k: inp[k] for k in ("scope", "issue", "task") if inp.get(k)}
    if about:
        parts.append("## This chat is about\n" + json.dumps(about, ensure_ascii=False, indent=1))
    for f in inp.get("attachments") or []:
        head = f"## Attached file: {f.get('name')} ({f.get('content_type')}, {f.get('size')} bytes)"
        body = f.get("text") or f.get("note") or "(not a text file: only its name is shown to you)"
        parts.append(f"{head}\n{body}")
    return "\n\n".join(p for p in parts if p.strip())


def parse_tasks(raw: str) -> list[dict]:
    """The tasks in a propose answer's JSON. Anything that is not `{"tasks": [{...}]}` gives no tasks: a model's
    odd answer must not fail a run that finished."""
    m = re.search(r"\{.*\}", raw, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return []
    tasks = data.get("tasks") if isinstance(data, dict) else None
    out = []
    for t in tasks[:12] if isinstance(tasks, list) else []:
        if isinstance(t, dict) and (title := str(t.get("title") or "").strip()):
            est = t.get("estimate")
            out.append({"title": title[:500], "description": t.get("description") or None,
                        "estimate": est if isinstance(est, int) else None})  # fmt: skip
    return out


def as_dict(row) -> dict:
    """A row as a JSON-safe dict (uuid and datetime become strings): RPC results go straight to JSONResponse."""
    return jsonable_encoder({c.key: getattr(row, c.key) for c in row.__table__.columns})


async def _load(run: Run) -> tuple[dict, dict, str, list[dict]]:
    async with Session() as db:
        agent = await db.get(Agent, run.agent_key)
        if agent is None or agent.status != "active":
            raise RuntimeError(
                f"agent '{spaces.shown(run.workspace_id, run.agent_key)}' is missing or disabled"
            )
        harness = await db.get(HarnessProfile, run.harness_key)
        pv = await db.scalar(select(PromptVersion).where(PromptVersion.agent_key == agent.key,
                                                         PromptVersion.version == agent.prompt_version))  # fmt: skip
        keys = list(
            dict.fromkeys([*(agent.skills or []), *((run.input or {}).get("skills") or [])])
        )  # + the chat's
        skills = list(
            (await db.execute(select(Skill).where(Skill.key.in_(keys)).order_by(Skill.key))).scalars()
        )
        return as_dict(agent), as_dict(harness), (pv.body if pv else ""), [as_dict(s) for s in skills]


async def _set(run_id: uuid.UUID, **values) -> bool:
    """Change a run that goes on. False: it has ended, and nothing was written."""
    async with Session() as db:
        res = await db.execute(update(Run).where(Run.id == run_id, Run.status.in_(ACTIVE)).values(**values))
        if ends := bool(res.rowcount) and "finished_at" in values:
            await notices.run_ended(db, run_id)
        await db.commit()
    if ends:
        notices.wake()
    return bool(res.rowcount)


async def _store_end(run_id: uuid.UUID, **values) -> bool:
    for pause in END_PAUSES_S:
        try:
            return await _set(run_id, **values)
        except Exception as e:  # noqa: BLE001  (Postgres is away: a finished run is worth waiting for)
            log.warning("run %s: its end could not be stored yet: %s", run_id, type(e).__name__)
            await asyncio.sleep(pause)
    return await _set(run_id, **values)


def storable(v):
    """Without NUL characters: Postgres takes none, neither in a text nor in JSON."""
    if isinstance(v, str):
        return v.replace("\0", "")
    if isinstance(v, dict):
        return {storable(key): storable(x) for key, x in v.items()}
    return [storable(x) for x in v] if isinstance(v, list) else v


def clean_result(result: dict, redactor: Redactor) -> dict:
    """The result without secrets. From a patch only the known ones are cut: the patterns for unknown ones also match
    ordinary words, and a changed line breaks the patch."""
    out = redactor.value({key: v for key, v in result.items() if key != "patch"})
    if patch := result.get("patch"):
        out["patch"] = patch
        for secret in redactor.secrets:
            out["patch"] = out["patch"].replace(secret, MASK)
        if out["patch"] != patch:
            out["git"] = {
                **(out.get("git") or {}),
                "patch_error": f"the patch held a secret: it reads {MASK} now",
            }
    return storable(out)


async def _claim(run_id: uuid.UUID) -> bool:
    """queued → running in one statement. False: the run is no longer queued (canceled before it started), so
    nothing may run and nothing may be written."""
    async with Session() as db:
        res = await db.execute(
            update(Run).where(Run.id == run_id, Run.status == "queued")
            .values(status="running", started_at=datetime.now(UTC), owner=settings().instance)
        )  # fmt: skip
        await db.commit()
        return bool(res.rowcount)


async def _model_key(workspace_id: str) -> str | None:
    """The workspace's model key, for the redactor only (the cached settings read; None when it fails)."""
    try:
        return (await models.workspace_conf(workspace_id)).get("api_key")
    except Exception:  # noqa: BLE001  (routing reports the real problem)
        return None


async def _routed(routing, control: Control):
    """The run's Route, unless the person stops the run first: a deploy or a wait for a slot can take minutes.
    A stop cancels the wait (utils/occ_agents.acquire gives its lease back) and raises Stopped."""
    task = asyncio.ensure_future(routing)
    stop = asyncio.create_task(control.stopped.wait())
    try:
        await asyncio.wait({task, stop}, return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            return task.result()
        task.cancel()
        await asyncio.wait({task})
        if not task.cancelled() and task.exception() is None:
            await end_lease(task.result())  # it finished in the same moment: give the lease back
        raise Stopped("stopped by user")
    finally:
        stop.cancel()
        if not task.done():
            task.cancel()


def ask_of(run: Run, agent: dict, harness: dict) -> tuple[str | None, str | None]:
    """The model and effort to route with. OpenClaw Enterprise: only what the run asked for (the agent's own are
    used, R90). Codex: the run's, else the agent's, else the harness's."""
    inp = run.input or {}
    if run.runner == "oce":
        return inp.get("model"), inp.get("effort")
    return (inp.get("model") or agent.get("model") or harness["model"],
            inp.get("effort") or agent.get("effort") or harness["reasoning_effort"])  # fmt: skip


def session_key_of(run: Run) -> str:
    """One session per workspace, agent, person and conversation. The person is part of it: a conversation
    string that another member sends must never reach this person's OCC session. It is quoted, because both may hold
    a ':': the last one of the key is always the one before the conversation."""
    by, conv = run.trigger.get("by") or "-", run.trigger.get("conversation") or run.id
    return f"ws:{run.workspace_id}:agent:{run.agent_key}:by:{by}:{quote(str(conv), safe='')}"


def prompt_tool_names(runner: str, allowed: list[tool_bridge.ToolSpec]) -> list[str]:
    """The tool names the model sees: oce runs use the wire names (runners/oce.py WIRE), Codex the real ones."""
    return [oce.wire_name(t.name) if runner == "oce" else t.name for t in allowed]


async def end_lease(route) -> None:
    """End a run's lease on its OCE Agent (utils/models.release). Never raises."""
    if route is None:
        return
    try:
        await models.release(route)
    except Exception as e:  # noqa: BLE001  (the lease expires on its own; the run's result matters more)
        log.warning("could not end an agent lease: %s", type(e).__name__)


async def _credentials(run: Run, token: str, space: Space | None = None) -> dict:
    """Code runs on a repository: a repo-scoped GitHub token from work-svc (Cedar `tools.write` on the project), or
    the repository that the control namespace holds (R91)."""
    if space is not None:
        return (
            await repositories.credentials(space, run.trigger.get("repository"))
            if run.runner == "codex"
            else {}
        )
    if run.runner != "codex" or not run.trigger.get("repository_id"):
        return {}
    return await clients.as_agent("secrets.run_credentials", token,
                                  repository_id=run.trigger["repository_id"]) or {}  # fmt: skip


async def execute(run_id: uuid.UUID) -> None:
    async with Session() as db:
        run = await db.get(Run, run_id)
    r = redis()
    token = await r.hget(k("run", run_id, "secrets"), "run_token")
    redactor = Redactor([token])
    emit = Emitter(run_id, redactor)
    control = Control(run_id)
    mcp_key = pysecrets.token_urlsafe(32)
    ctx = route = None
    claimed: bool | None = None  # None: the claim was not reached (Redis or Postgres failed before it)
    status, error, refused = "failed", None, False
    try:
        await control.start()  # before the claim: from `running` on, every Stop reaches this process
        claimed = await _claim(run_id)
        if not claimed:
            return  # canceled while queued: `runs.control` already wrote the end of this run
        space = await spaces.get(run.workspace_id)
        if not token and space is None:  # a control namespace's run has no token: it never calls work-svc
            raise RuntimeError("run token expired before the run started; start it again")
        agent, harness, profile, skills = await _load(run)
        creds = await _credentials(run, token or "", space)
        redactor.add(await _model_key(str(run.workspace_id)))  # known before any error can name it

        async def deploying(model: str, effort: str | None, reason: str = "starting") -> None:
            """Tells the person why the run waits: the agent is starting, or every slot is busy."""
            await emit("agent.deploying", {"agent_key": agent["key"], "name": agent["name"], "model": model,
                                           "effort": effort, "reason": reason})  # fmt: skip

        # runner oce: the agent's own OCE Agent, leased until the run ends (deployed first when it is stopped)
        model, effort = ask_of(run, agent, harness)
        route = await _routed(models.route(str(run.workspace_id), model, effort, runner=run.runner,
                                           lease=str(run_id), on_deploy=deploying, agent=agent), control)  # fmt: skip
        redactor.add(mcp_key, route.api_key, (creds.get("github") or {}).get("token"))
        issue_id = run.trigger.get("issue_id")
        pack = (
            await clients.context_pack(str(run.workspace_id), issue_id, str(run.agent_user_id))
            if issue_id
            else None
        )
        allowed = await tool_bridge.for_run(run.workspace_id, agent, run.rules)
        prompt = assemble(kind=run.kind, agent_name=agent["name"], profile_body=profile, skills=skills,
                          harness=harness, rules=run.rules, tool_names=prompt_tool_names(run.runner, allowed),
                          context_pack=pack, input_text=input_text(run.kind, run.input),
                          space=space is not None)  # fmt: skip
        tool_ctx = tool_bridge.ToolCtx(run_id, str(run.workspace_id), run.agent_key, str(run.agent_user_id), token or "",
                                       run.kind, run.trigger, max_calls=harness["max_tool_calls"])  # fmt: skip
        session_key = session_key_of(run)
        ttl = int(harness["timeout_s"] + HOLD_MAX_S + 600)
        await r.set(k("mcp", mcp_key), str(run_id), ex=ttl)

        async def on_status(s: str) -> None:
            """Store the status. A wait for a person holds the timeout, so the /mcp key must live on with it."""
            await _set(run_id, status=s)
            with contextlib.suppress(Exception):  # Redis down: only the key's life is at stake, not the run
                await r.expire(k("mcp", mcp_key), ttl)

        # one `result` for the runner and the tools: tasks_propose and agents_propose write into it
        ctx = RunContext(run_id=run_id, workspace_id=str(run.workspace_id), kind=run.kind, agent=agent,
                         harness=harness, prompt=prompt, tools=allowed, tool_ctx=tool_ctx, emit=emit,
                         redactor=redactor, control=control, session_key=session_key, trigger=run.trigger,
                         input=run.input, secrets={**creds, "mcp_key": mcp_key}, route=route,
                         result=tool_ctx.result, created_at=run.created_at, on_status=on_status)  # fmt: skip
        if space is not None:
            ctx.space = space
            tool_ctx.guard = authz.tool_guard(space, ctx)
        LIVE[str(run_id)] = ctx
        await _set(run_id, prompt_hash=prompt.hash, prompt_version=agent["prompt_version"],
                   session_key=session_key[:300], model=route.model, effort=route.effort)  # fmt: skip
        await emit("run.started", {"runner": run.runner, "harness": run.harness_key, "prompt_hash": prompt.hash,
                                   "layers": prompt.layers, "tools": [t.name for t in allowed],
                                   "model": route.model, "effort": route.effort, "requested_model": route.requested,
                                   "requested_effort": route.requested_effort, "agent_id": route.agent_id,
                                   "agent_key": agent["key"], "revision": route.revision})  # fmt: skip
        # the clock is held while a person is waited for (an approval, a pause): RunContext.set_status
        async with asyncio.timeout(harness["timeout_s"]) as ctx.deadline:
            await RUNNERS[run.runner](ctx)
        if run.kind == "propose" and "tasks" not in ctx.result:
            ctx.result["tasks"] = parse_tasks(ctx.text)
        status = "succeeded"
    except Stopped as e:
        status, error = "canceled", redactor.text(str(e))
    except TimeoutError:
        status, error = "failed", "timed out"
    except REFUSED as e:
        status, error = "failed", redactor.text(str(e))
        # nothing reached the agent, and it may soon: a task waits then (task_engine.Step.later)
        soon = isinstance(e, models.TooSoon) or str(e) in occ_agents.NOT_NOW
        refused = soon and not (ctx and (ctx.text or ctx.tool_ctx.calls))
        log.info("run %s refused: %s", run_id, error)
    except Exception as e:  # noqa: BLE001
        status, error = "failed", redactor.text(str(e))[:2000] or type(e).__name__
        # the redacted text and where it happened; never the raw exception (it may echo a key)
        where = "".join(traceback.format_tb(e.__traceback__)[-6:])
        log.error("run %s failed: %s: %s\n%s", run_id, type(e).__name__, error, where)
    finally:
        LIVE.pop(str(run_id), None)
        await control.close()
        await end_lease(route)
        with contextlib.suppress(Exception):  # Redis down: the keys end by themselves
            await r.delete(k("mcp", mcp_key), k("run", run_id, "secrets"))
    if claimed is None:  # then the failure is still written, unless the run was canceled meanwhile
        claimed = await _claim(run_id)
    if not claimed:
        return
    output, error = storable(redactor.text(ctx.text if ctx else "")), storable(error)
    result = clean_result(ctx.result if ctx else {}, redactor) | ({"refused": True} if refused else {})
    if not await _store_end(run_id, status=status, error=error, output=output[:100_000], result=result,
                            thread_id=ctx.thread_id if ctx else None, finished_at=datetime.now(UTC)):  # fmt: skip
        log.warning("run %s was marked as lost before its end (%s) could be stored", run_id, status)
        return
    result.pop("patch", None)  # it can be large: it is in the run's result
    # with Redis down, whoever follows the run gets its end from Postgres (events.follow)
    await emit(
        "run.finished", {"status": status, "error": error, "output": output[:20_000], "result": result}
    )
    if run.trigger.get("task_group"):
        task_engine.wake()
