# Plan U5 — oce-svc (R31–R39)

Specs: [oce-svc.md](../../../specs/oce-svc.md), [agent-runs.md](../../../specs/agent-runs.md),
[github-app.md](../../../specs/github-app.md). Scope: oce-svc, plus the work-svc and infra glue it needs.
Out of scope here: context-svc (U4) and frontend screens (follow-up).

> **Superseded by R88 (2026-12-17):** OpenClaw (gateway, image pin, console, model-router files,
> `make agentic-up/down`) was removed in R88 step 1. Runner `openclaw` is now `oce`, and `docs/openclaw.md` is
> replaced by [oce.md](../../../services/oce-svc/docs/oce.md). Chat and plan runs go to OpenClaw Enterprise, which is
> not connected yet ([R88 plan](r88-openclaw-enterprise.md)). The items below are history.

## Local runtime (R31)
- [x] Verify against current OpenClaw + Codex docs: gateway HTTP API, MCP/tool hookup, whether the image ships a Codex harness, `codex app-server` protocol. Pin versions.
- [x] `openclaw` (+ `codex-runner` if needed) in `infra/local/compose.yaml`, profile `agentic`; config in `infra/local/openclaw/`
- [x] `scripts/dev-env.sh`: random `OPENCLAW_GATEWAY_TOKEN`; `make agentic-up/down`, `make agentic-on/off`

## Data (R38)
- [x] `app/db.py`, `app/models/`, Alembic in `services/oce-svc/migrations` (schema `oce`); drop `create_all`
- [x] Tables: agents, prompt_versions, skills, harness_profiles, runs, run_events, approvals, agent_proposals
- [x] Seeds: `orchestrator` profile, skills, harness `chat-safe` / `plan-safe` / `code-sandboxed`

## Runs, prompts, harness (R35, R36)
- [x] Split `app/main.py` into the layout in the spec (≤ 500 lines/file, lazy imports)
- [x] Prompt assembly (7 layers, hash stored per run) + `agents.enhance_prompt`
- [x] Runners: `openclaw` (chat/propose/plan, streaming) and `codex` (app-server, sandbox dir per run, approvals)
- [x] `runs.start/get/cancel/approve`, events to Redis `run:<id>` + `oce.run_events`; per-agent/workspace limits
- [x] Keep `tasks.propose` / `tasks.execute` / chat working as run kinds

## Tools and Cedar (R33)
- [x] work-svc: mint agent run token; RPC methods that act as an agent take `run_token`
- [x] oce-svc `/mcp` tool bridge: register only `rules.tools_allow`; every call → work-svc RPC (Cedar decides)
- [x] work-svc RPC `artifacts.create`; relay `GET /api/v1/agentic/runs/{id}/stream`, `POST …/runs/{id}/approve`

## Orchestrator (R32)
- [x] work-svc seeds `orchestrator` per workspace when NON_AGENTIC=FALSE
- [x] `agents.propose` tool → proposal; work-svc `GET/POST /api/v1/agentic/agent-proposals[/{id}/accept]`
- [x] `DELETE /api/v1/agentic/agents/{key}` (disable)

## GitHub App (R34)
- [x] work-svc `PUT/GET /api/v1/workspaces/{ws}/integrations/github` (encrypted, `workspace.manage`) + migration
- [x] work-svc RPC `secrets.github_token` (repo + permission scoped); `.env` fallback
- [x] oce-svc: token into the Codex sandbox only, redacted everywhere; branch `agent/<key>/<issue>`, PR, no default-branch push

## Ingress and console login (R40–R42, 2026-12-17)
- [x] R40: OpenClaw `2026.12.13` is still the latest stable tag (2026-12-17; `2026.12.15-beta.2` is a prerelease)
- [x] R41: nginx `1.30.9-alpine` ingress on `127.0.0.1:8080` (`infra/local/ingress/`): `doublea.localhost` (Vite + `/api`, `/rpc` 404), `openclaw.doublea.localhost`, Entra callbacks on `localhost`; cloud F5 mapping in specs/deploy.md
- [x] R42: OpenClaw in trusted-proxy mode on its own network; nginx `auth_request` → work-svc `/console-auth/check` → Cedar `openclaw.console` (workspace admins); oce-svc API through an nginx listener on `127.0.0.1:18789` that checks the token
- [x] R42: work-svc login for the console (email + password, rate limited) and Microsoft Entra ID (PKCE, nonce, browser-bound state, tid:oid, `xms_edov` linking, redirect hop to `localhost`, one-time browser-bound tickets); app sign-in `/api/v1/auth/entra/{start,callback}` → `/auth/callback?t=` → `POST /api/v1/auth/entra/redeem` (no token in URLs)
- [x] Tests: Cedar `openclaw.console`, Entra token checks and flow, console gate (124 work-svc tests); live: admin logs in and the Control UI connects, member/owner 403, oce-svc `/v1/models` through the listener
- [ ] Frontend: Microsoft button → `/api/v1/auth/entra/start` and an `/auth/callback?t=` page that redeems the ticket (`custom/session/`, not this unit; contract in specs/auth.md)
- [x] GitHub App `double-app-locally` (App ID + installation in `.env`, key in `.data/secrets/`, git-ignored); repo token minted for a test repo
- [ ] Live Entra sign-in (needs an Entra app registration); unique index on `users.external_id` (migration)

## R45/R46 check of the frontend session's work (2026-12-17)
- [x] Signed-in click-through (workspace admin): /agents list + rules, New agent (create), Improve with AI (error shown in form), Edit prefill (key read-only), Disable (inline confirm), chat sidebar picker → chat with the new agent (oce-svc error shown); team owner via API: unowned team / no team / others' agents → 403
- [x] Fixed (work-svc): orchestrator never saved (GET flushed without commit → /agents/orchestrator/* 404, /agents page blocked ~1 min); PUT never removed unticked teams; clear 409 for editing the orchestrator
- [x] Fixed (oce-svc): OpenAI's masked key echo in run errors now redacted; `agents.get` returns no profile when it was derived from the description
- [x] Review (4 lenses + verifiers) → fixed in work-svc: agent keys are global, so a key in another workspace is "taken" (no cross-workspace edit); team and team-drop queries scoped to the workspace; enhance-prompt key must be in the workspace; accepting a proposal never replaces an agent (409); only admins re-enable a disabled agent; `AgentOut.can_edit/can_disable`; owners may send back a team they do not own unchanged; sidebar chats (no issue) private to their starter + `agent.manage`; `/chat` sends `started` first and passes `: ping`. R32 text now matches R46 (owners accept for their teams)
- [x] Frontend follow-ups sent to the frontend session (review findings: NON_AGENTIC route/config, guest chat, Edit/Disable by `can_*`, proposals buttons + double accept, stream watchdog, abort listeners, i18n, `confirm()`); note in the shared notes folder `r45-r46-review-frontend.md`
- [x] Verify round (2 lenses + verifiers) → fixed: agent **home workspace** = first membership (an invite by the agent's email gave another workspace control); new key reserved before the oce-svc registry write (race); PUT matches `can_edit` (owners must still own a current team); run list filtered in oce-svc (`viewer`) and paged, one issue.read per issue; proposals with bad team ids → 422 on accept, reject still works; oce-svc refuses non-uuid team_ids; accept marks the proposal before the commit; orchestrator create retries once. Live-checked on test servers + a rolled-back real-DB check of the home rule
- [x] Verify round 3 → fixed: accept refuses decided proposals (409) and finishes an accepted one whose commit failed; `_out` before decide; orchestrator found by key or email (a person holding its address no longer breaks GET /agents) and a twice-lost race is fine when the rows exist; run list dedups across pages; paging tests; docs say reserve → upsert → commit
- [x] `invite_member` (workspaces.py, with the user's OK) refuses agent users (409) and new `@agents.doublea.local` addresses (422): an agent's memberships come only from the agents routes, so its first membership is its home; live-checked on :8100
- [ ] Follow-ups for the work-svc handler: member lists still show agent users with NON_AGENTIC=TRUE (`workspaces.py`)
- [x] `remove_member` is not built yet (U7, spec row N): its spec row, the U7 plan (5f) and specs/auth.md now say it refuses agent users (409)

## NON_AGENTIC (R39)
- [x] TRUE: work-svc never builds an oce client or seeds; oce-svc refuses all; test both values

## Docs (R37)
- [x] `services/oce-svc/docs/`: api.md, runs.md, harness.md, prompts.md, openclaw.md, codex.md, data.md
- [x] Update specs/api.md, specs/auth.md, specs/data-model.md where the code changed

## Verify
- [x] Unit tests: prompt assembly, tool filter, token redaction, run-token checks, NON_AGENTIC both ways
- [ ] End to end (NON_AGENTIC=FALSE + OpenAI key): a person creates agents (R89: none is built in) → one proposes tasks → Codex run on a test repo opens a PR

## Built (2026-12-16) — notes where the design moved
- OpenClaw `2026.12.13` (bundles Codex `0.177.4`); no separate codex-runner: code runs use a per-run container from
  `doublea-sandbox:0.177.4` (Codex binary from the OpenClaw image + polyglot toolchains). R53–R55.
- Tools: OpenClaw runs use OpenResponses client function tools (its MCP servers take only static headers); Codex
  uses `/mcp` with a per-run bridge key. The run token stays in oce-svc.
- Live runs: scheduler (Redis queue, slots, leases, recovery), resumable SSE (`seq` = SSE id), stop/pause/resume,
  messages (Codex `turn/steer`), approvals. work-svc routes `/api/v1/agentic/runs*` (approve is
  `POST …/runs/{id}/approvals/{approval_id}`).
- GitHub settings: built by U4 as Organization settings (`/workspaces/{ws}/settings/github-app`, Cedar
  `settings.manage`, `workspace_secrets`), not `integrations/github` + `workspace.manage`. U5 added
  `secrets.run_credentials` (run token, Cedar `tool.fs_write`). The token never enters the sandbox: oce-svc does
  clone/push/PR on the host (the box above said "into the sandbox only"; the safer design replaced it).
- Orchestrator: added to a workspace when agents are listed (agentic routes only), not by `make seed`.
- Cedar: `agent.create` on Team (team owners, R46); agents get `tools.run` in their own projects (sandbox only).
- Model router (R59): [u5-model-router.md](u5-model-router.md).
- Not done: E2E (needs an OpenAI key + a GitHub App).
