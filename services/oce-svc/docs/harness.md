# Harness profiles

A harness says **how** a run executes. **What** an agent may do is Cedar's job (rules from work-svc), never the
harness's. Table `oce.harness_profiles`; RPC `harness.list` / `harness.upsert`; an agent has one `harness_key`.

| Field | Meaning |
|---|---|
| `runner` | `oce` (chat, propose, plan on an OpenClaw Enterprise Agent, R88: [oce.md](oce.md)) or `codex` (code in a sandbox). R88 renamed `openclaw` → `oce` (Alembic data migration) |
| `model`, `reasoning_effort` | Codex runs only: used when neither the run nor the agent names a model, and only if the workspace admin enabled it, else the default model and its default effort (R59). On runner `oce` the model and effort belong to the agent (R90, [oce.md](oce.md#models)) |
| `sandbox` | Codex: `read-only` or `workspace-write` (writes only under `/work/repo`) |
| `approval` | Codex: `every-write` → `untrusted` (ask before commands and file changes), `on-request`, `never`. In a sandbox Pod `on-request` is sent as `untrusted` too (R92): the Pod is the wall there, so Codex would ask for nothing |
| `network` | Codex sandbox commands: `off` / `on` |
| `output` | `text` or `json` (the output contract asks for JSON) |
| `max_output_tokens`, `timeout_s`, `max_tool_calls` | limits. The timeout ends the run as `failed`; it counts only while the run is `running`, not while it waits for a person ([runs.md](runs.md#timeouts)). Past `max_tool_calls` the model gets one more answer, then the run fails ([runs.md](runs.md#tools)) |
| `max_concurrent` | running runs per agent per workspace (scheduler slot) |

In the control API (R91) a Codex harness is called a **sandbox** ([OCE-API.md](OCE-API.md#sandboxes)). It belongs to a
task, not to an agent, and has its own `image`, `cpus` and `memory` within the installation's limits.

## Seeded (`app/seeds.py`, written only when missing)
| Key | Runner | Use |
|---|---|---|
| `chat-safe` | oce, text, 300 s, 4 at a time | chat |
| `plan-safe` | oce, json, 600 s | task proposals, plans |
| `code-sandboxed` | codex, workspace-write, network off, every-write, 1800 s, 1 at a time | code runs |
| `ask-default` | oce, text, 900 s, 20 at a time | `ask` in the control API (R91) |
| `code-auto` | codex, workspace-write, network off, approval never | tasks of the control API that name no sandbox (R91) |

`kind=code` always uses `code-sandboxed` (or another codex harness); a chat or plan run for an agent with a codex
harness swaps to `chat-safe` / `plan-safe`.

The seed also adds four skills when missing: `task-breakdown`, `estimation`, `code-review`, `agent-design`.

**No agent is seeded (R89).** A workspace starts with none: admins and team owners create each agent with
"+ New agent" (work-svc `PUT /agents` → `agents.upsert`) and pick one of these harness profiles for it.
`agents.list` answers `[]` until then. Rows that an older version seeded (`planner`, `assistant`, `coder`,
`orchestrator`) stay in the database; the reconcile disables the ones work-svc no longer has as active agents
(R90, [oce.md](oce.md#reconcile)).

**Agent proposals (R32, R90).** An admin ticks "May design new agents" on any agent (`can_propose_agents`). That
agent gets the tool `agents_propose` while Cedar gives it `context_read`. A person accepts a proposal in work-svc,
which runs the normal create. An accepted agent never gets the flag by itself, and the key `orchestrator` stays
reserved.
