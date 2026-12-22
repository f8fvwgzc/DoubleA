# Runs (R35, R53–R55)

A run is one agent doing one job: `chat`, `propose` (tasks for an issue), `plan` or `code`. work-svc starts it
(Cedar checks, rules, run token) with `runs.start`; oce-svc queues it, executes it, streams events, stores the result.

```
work-svc POST /api/v1/agentic/runs ──runs.start──▶ oce-svc ──Redis queue──▶ worker ──▶ runner
   ▲  SSE relay (Cedar)                               │                           ├─ oce: OCE Agent (OCC chat)
   └──────── GET /v1/runs/{id}/events ◀── Redis stream + oce.run_events ◀── emit ─┴─ codex: app-server in a sandbox
```

An `oce` run (chat, propose, plan) talks to its agent's own OpenClaw Enterprise Agent through OCC chat (R88, R90,
`runners/oce.py`, [oce.md](oce.md)). The model and effort are the agent's, not the chat's. Codex code runs are
unchanged.

## Lifecycle
`queued → running ⇄ waiting (approval) ⇄ paused → succeeded | failed | canceled`
1. `runs.start` checks the agent and harness, refuses an agent of another workspace or one without a workspace
   (`-32009`, R90), refuses early when OpenAI is not configured (R59), gives the run the workspace's next number
   (`oce.run_counters`, R79), stores the run,
   puts the run token in Redis (`oce:run:<id>:secrets`, TTL 30 min) and enqueues it.
2. A worker (`app/scheduler.py`, `OCE_WORKERS` per instance, at least 9 with the default limits) takes it when a
   slot is free: at most
   `MAX_RUNS_PER_WORKSPACE` running per workspace and the harness `max_concurrent` per agent (atomic Lua). Full →
   it is parked, and the next free place wakes the oldest one that may start. The worker holds a lease `oce:lease:<id>` (30 s, heartbeat 10 s). The same heartbeat keeps
   the two slot counters and the run's slot mark `oce:slot:<id>` alive, so a run that is held for a person keeps
   its slot. Whoever deletes the mark gives the slot back, so it is given back once.
3. `features/execute.py`: open the control channel, then claim the run (`queued → running` in one conditional
   UPDATE; a run canceled in the queue is never started); load agent, harness, prompt version, skills; route the
   model (R59; an `oce` run leases its agent's own OCE Agent, which may sync and deploy it first:
   [oce.md](oce.md#slots); a Stop during that wait ends the run); fetch code-run credentials; get the context
   pack; filter tools; assemble the prompt ([prompts.md](prompts.md)); run the runner inside the harness timeout
   ([timeouts](#timeouts)); store output, result, model, effort (the ones used), prompt hash. The Agent lease ends
   when the run ends, however it ends. Errors are redacted before they are logged, stored or sent: the workspace's
   model key is known to the redactor before routing starts.
4. Restart: queued runs are requeued. A running run without a lease at two looks, 40 s apart, is marked failed (`oce-svc
   restarted during the run`) and its slot is given back: 40 s after the start, or 80 s when the dead process's lease (30 s)
   was still alive then. Two looks, because Redis may have lost the leases of runs that go on in another instance.

<a id="events"></a>
## Events
Every event gets a per-run `seq` and goes to the Redis stream `oce:run:<id>:events` in one step (a Lua script, so the
stream has the order of the numbers; no Redis Cluster) (live, kept 1 hour after the end) and to `oce.run_events` (durable). High-volume types are live-only: `delta`, `command.output`,
`reasoning.delta`, `diff`, `usage`; the full text is stored once in `message`. All payloads are redacted first
(known secrets + token patterns).

| Type | Data |
|---|---|
| `run.queued`, `run.started` | runner, harness, `model`, `effort` (used; on `oce` the agent's own), `requested_model`, `requested_effort` (what the run asked for, when it differs), `agent_key`, `agent_id` (the OCE Agent; null for Codex), `revision` (that Agent's active revision), prompt hash + layers, tools |
| `agent.deploying` | `{agent_key, name, model, effort, reason}`: an `oce` run waits before `run.started`. `reason` `starting`: its Agent deploys; `waiting`: every agent slot is busy. Each at most once per run |
| `delta` | `{text}` streamed text |
| `message` | full assistant message (Codex; `oce`: each answer, also one cut off) |
| `tool.call`, `tool.result` | name, arguments / ok, result |
| `user.message` | a message a person inserted (`queued` or `steered`) |
| `run.paused`, `run.resumed` | by |
| `workspace.ready`, `thread.started`, `turn.started`, `turn.finished` | Codex: branch/base, thread id, turn |
| `command`, `command.output`, `file_change`, `diff`, `reasoning`, `usage`, `error` | Codex items |
| `approval.needed`, `approval.resolved` | `{approval_id, kind, request}` / `{approval_id, decision}`. Chat tool approvals (R82): kind `tool`, plus `tool`, `summary`, `arguments`. A run that ends while it waits (timeout, shutdown) resolves its approval as `cancel` first |
| `artifact`, `agent.proposed` | saved output (PR, patch) / agent proposal (R32: an agent with "May design new agents" called `agents_propose`) |
| `run.finished` | `{status, error, output, result}`, always last. `output` is cut at 20,000 characters here; the run row (`runs.get`) keeps 100,000, and work-svc reads it from there when it saves a long chat answer |

**Resume:** SSE frames carry `id: <seq>`. Reconnect with `Last-Event-ID` (or `?since=`) and the stream replays
everything after it from Redis (or Postgres once Redis expired; no deltas there), then follows live. No gap, no
duplicate. work-svc relays it at `GET /api/v1/agentic/runs/{id}/stream` after its Cedar check.

## Live control (R55)
REST on work-svc (`/runs/{id}/control|messages|approvals/{aid}`) → oce `runs.*` → Redis pub/sub
`oce:run:<id>:control` → the instance running it (any oce-svc instance can take the call; `-32010` if none holds
the run). Who: the person who started the run, or someone with `agent.manage`.

| | Codex runs |
|---|---|
| stop | `turn/interrupt`, then the container is removed |
| pause | `turn/interrupt`, thread kept; waits |
| resume | a new turn on the same thread |
| message | `turn/steer` into the running turn, else the next turn |
| approval | answers `item/commandExecution/requestApproval` / `item/fileChange/requestApproval`; timeout → decline. Runs with `approval: ask` (R82) also wait before every tool in `ASK_FIRST` (`issues_comment`, `artifacts_save` and the R86 writes `teams_create`, `projects_create`, `issues_create`, `issues_update`, `tasks_create`, `tasks_update`); decline → the model is told no; `acceptForSession` → that tool is not asked again in the run (`runners/approval.py`) |

| | `oce` runs (R88) |
|---|---|
| stop | cancels the open OCC request (the native turn may still finish in OCE; our tools are client-side, so none runs); the rest of a tool round is skipped. A Stop while the Agent deploys or the run waits for a slot ends the run too |
| pause | cancels the open request; waits. In a tool round the calls that have not started wait too (the call that is running finishes). A call that waits for an approval is not held open: its approval is closed as `cancel`, and the call goes through its gate again after resume |
| resume | a pending tool round first, then the queued messages, else "Continue where you stopped." |
| message | queued (`user.message` with `queued: true`) and sent after the current answer; no steering over HTTP |
| approval | `approval: ask` runs wait before every tool in `ASK_FIRST`, between two OCC requests (nothing held open) |

A queued run is stopped directly (no instance involved): one conditional UPDATE, `queued → canceled`. If a worker
claimed the run in the same moment, the stop goes to that worker instead.

<a id="timeouts"></a>
### Timeouts and waiting for a person
- The harness `timeout_s` counts only while the run is `running`. While it is `waiting` (an approval) or `paused`
  the clock is held; `running` gives the rest of the time back. So a person's thinking time is not the agent's.
- A hold lasts 1 hour at most (`HOLD_MAX_S`). A run that waits longer fails with "timed out", so a forgotten pause
  does not keep its agent busy for good.
- An approval that nobody answers in `APPROVAL_TIMEOUT_S` (900 s) counts as decline, and the model is told so.
- A run that ends while an approval is open closes it as `cancel` (`approval.resolved`), so no card stays open on a
  finished run. A pause does the same for every run: a Codex turn is interrupted, and an `oce` run asks again after resume.
- Known limit: work-svc run tokens live 30 minutes (60 for code runs). After a longer wait, work-svc refuses the
  run's tool calls as "invalid or expired run token".

<a id="tools"></a>
## Tools
Tools come from Cedar (`rules` from work-svc `authz.rules` + issue-level actions). `features/tools.py`:

| Tool | Gate | work-svc call (run token, Cedar per call) |
|---|---|---|
| `issues_get`, `issues_list`, `context_issue` | `tools_allow` has `context_read` | `issues.get`, `issues.list`, context-svc `context.issue` |
| `knowledge_search`, `graph_neighbors` (R90) | `tools_allow` has `context_read` | none: context-svc `context.search` (RAG over the workspace's knowledge) and `context.neighbors` (what is linked to one node of the graph). See below |
| `issues_comment` | action `comment.create` | `issues.add_agent_comment` |
| `artifacts_save` | action `artifact.create` | `artifacts.create` (MinIO + row, team visibility) |
| `tasks_propose` | action `task.write` | none: the tasks become the run's `result.tasks` and wait for a person to accept |
| `web_search` | `tools_allow` has `web_search` (Cedar `tool.web_search`, in `tools.read`) | none: oce-svc calls OpenAI's hosted `web_search` with the workspace key and enabled model (`features/web_tools.py`), returns `{answer, sources, searches}`; works with the sandbox network off (R87) |
| `agents_propose` | the agent has `can_propose_agents` (an admin ticked "May design new agents", R32, R90) and `tools_allow` has `context_read`; its key and the run's kind do not matter | none: `oce.agent_proposals`, a person accepts in work-svc. `team_ids` must be team ids (the `team_id` that `issues_get`/`issues_list` return); a team key fails back to the model. The key `orchestrator` cannot be proposed, and a proposal never carries the flag. Only the profile fields in their own shape are kept; a skill that does not exist fails back to the model with the list of the ones that do; a harness other than `chat-safe`, `plan-safe`, `code-sandboxed` becomes `chat-safe` |
| `teams_list`, `teams_get`, `projects_list`, `tasks_list` | `tools_allow` has `context_read` | `teams.list`, `teams.get` (members, labels, open iterations, estimate options, projects), `projects.list`, `tasks.list` |
| `teams_create` | action `team.create` | `teams.create`: the person who started the run owns the team, the agent joins as a member |
| `projects_create` | action `project.create` | `projects.create` (only in teams the agent is a member of) |
| `issues_create` | action `issue.create` | `issues.create` (starts in Backlog) |
| `issues_update` | action `issue.update` | `issues.update` with `changes` (null clears a field; `project_id` moves it within its team) |
| `tasks_create`, `tasks_update` | action `issue.update` (Cedar gives it exactly like `task.write`) | `tasks.create` (marked `source=agent`), `tasks.update` |

The R86 tools (`features/platform_tools.py`) let an agent do a member's work in chat. work-svc
(`features/agent_actions.py`) checks every write with Cedar for the agent **and** for the person who started the run
(`by` in the run token), then runs the same route code people use, so activity rows and realtime events match the
UI. Agents never delete (they set Canceled) and never administer. `authz.rules` counts `project.create`,
`issue.create`, `issue.update`, `task.write` when the agent may do them on at least one of its teams / projects;
propose runs drop them (work-svc `start_run`), so a propose run still only proposes. All writes are in `ASK_FIRST`,
also on `/mcp` (a `/mcp` call for an "ask" run that another instance runs is refused).

**Knowledge tools (R90, `features/context_tools.py`).** OpenClaw Enterprise has no knowledge service of its own, so
RAG and the graph stay in context-svc. `knowledge_search {query, kinds?, limit}` (limit 1–10, the query cut at 1,000
characters) and `graph_neighbors {label, id, limit}` (limit 1–50; `label` must be one node type such as `Issue`).
The workspace and the agent id come from the run, never from the model. context-svc asks Cedar again with the agent
as principal. A result is at most 12,000 characters: rows that do not fit are left out from the end and `cut` says
how many are shown; one text field over 2,000 characters ends with `… (cut)`. A context-svc failure is a short tool
error ("… is not reachable right now. Go on without it"), never the end of the run. Known limit, as for
`context_issue`: the Cedar check is on the workspace, not on each team.

**Tool limit.** Every call counts against the harness `max_tool_calls`, also a call to a tool the run does not have
and a call the person declined. Over the limit nothing runs and the call gets `{"error": "tool call limit reached
(N): answer now with what you have, do not call more tools", "limit_reached": true, "max_tool_calls": N}`. On `oce`
runs the model then gets one more answer; if that answer asks for tools again the run fails with "tool call limit
reached (N)" instead of running until the harness timeout. So a run never fails on the limit before the model was
told. Once the limit is used up nobody is asked to approve a call: it will not run.

- `oce` runs (R88): the tools go to OCC as client function tools (`ToolSpec.chat()`); `web_search` goes out as
  `doublea_web_search` (it clashes with an OpenClaw tool) and comes back under its name. oce-svc runs each call
  (approval gate, tool bridge, Cedar in work-svc) and sends the result in the next request. OpenClaw's own tools are
  off in every Agent.
- Codex runs: MCP server `doublea` at `/mcp` with a random per-run bridge key (`oce:mcp:<key>` → run, deleted when
  the run ends). The run token never enters the sandbox. `tools/list` is the filtered list; `tools/call` returns
  `{content: [{type: text}], isError}`. The same limit applies.

<a id="code-runs"></a>
## Code runs (R44, R54)
- One container per run from `doublea-sandbox:<codex version>` (Codex from npm `@openai/codex` + its bubblewrap +
  polyglot toolchains: Python, Node, Go, Rust, Java, C/C++), `docker run -i --rm`, 2 CPUs, 4 GB, 1024 pids,
  `no-new-privileges`, no capabilities, read-only image, seccomp = Docker's default + user namespaces,
  parts of `.data/oce-runs/<run>` under `/work`: `repo` and `.codex`, read-only `repo/.git` and `.marketplaces`.
  Codex's own sandbox (bubblewrap: `workspace-write`, network per harness) and approval policy apply inside. See [codex.md](codex.md#two-walls-r87).
- Task threads (R87): with `trigger.thread` the folder is the task's (`.data/oce-runs/threads/<ws>/<task>`) and
  survives; the next run resumes the same Codex thread with only the new message, on the same branch and PR. One
  live code run per thread. work-svc starts these when a person assigns a task or issue to a code agent, and from
  `POST …/codex-thread/messages` ([specs/api.md](../../../specs/api.md)).
- Cedar: the agent needs `tools.run` and `tools.write` on the issue's project (agent.cedar); the caller needs
  `agent.use` and `issue.update` on the issue.
- GitHub: with `repository_id`, work-svc `secrets.run_credentials` gives a token for that one repository
  (contents + pull requests) after Cedar `tool.fs_write` on the project. oce-svc clones, commits, pushes
  `agent/<key>/<issue>` and opens the PR **on the host**; the token never enters the container. The default branch
  is never pushed. Without a repository: an empty repo and a patch artifact.
- Result: a `pull_request` or `patch` artifact on the issue + `artifact` event.
