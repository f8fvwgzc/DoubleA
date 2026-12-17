# R88: OpenClaw Enterprise replaces OpenClaw

User (2026-12-17): "Just Remove current OpenClaw! OpenClaw Enterprise is the point." Then: "all of sources from
OpenClaw remove! this is your first step. → OpenClaw Enterprise run! then integrate."
Evaluation: [openclaw-enterprise-evaluation.md](openclaw-enterprise-evaluation.md). Requirement: R88.

## Step 1: remove OpenClaw (the contract every part follows)

Backup of every file touched or deleted (most were never committed): `.data/attic/openclaw-2026-12-17/` (git-ignored).

- **Runner key** `openclaw` → `oce` (OpenClaw Enterprise). oce-svc Alembic data migration renames
  `harness_profiles.runner`; the harness `runner` pattern is `^(oce|codex)$`; seeds use `oce`.
- **Until step 3** `runners/oce.py` is the seam: an `oce` run fails with "OpenClaw Enterprise is not connected yet
  (R88): chat and plan runs are off until it is"; the prompt improver (`complete`) raises RpcError `-32013` with the
  same text (work-svc answers 503). Codex code runs are unchanged (own sandbox, `/mcp` bridge).
- **system.status** returns `{"oce": {"connected": false}, "sandbox_image", "openai_key_fallback", "workers"}`
  (no `openclaw_url`, `openclaw_health`, `openclaw_agents`).
- **Model router** (`utils/models.py`) keeps the pick: `workspace_conf` (60 s cache), `require_key`, `pick`,
  `route` → `Route(model, effort, api_key, base_url, requested)`. The OpenClaw runtime files (providers /
  agent-models / policy / keys / gens json, `.lock`, settle wait, `dw-*` providers, `held_pids`) are gone. The
  settings generation moves to Redis `oce:settings-gen:<ws>`, shared by every oce-svc process.
- **`models.sync {workspace_id}`** stays (work-svc calls it after an OpenAI settings change): it bumps the
  generation so every oce-svc process reads the settings again, and returns `{"ok": true}`. The reconcile loop is
  gone. Step 3 makes it push the key and models to OCE too.
- **work-svc**: the OpenClaw console gate is removed (`features/console_gate.py`, `/console-auth/*`, the
  `dx_console` cookie, Cedar action `openclaw.console`, `console_url` / `CONSOLE_URL`, its tests). The app's own
  Entra sign-in stays. `_push_to_openclaw` → `_settings_changed`. `AgentIn.openclaw_agent` (legacy, ignored) is
  removed.
- **Infra**: compose `openclaw` service, network `doublea_openclaw_edge`, the ingress console host, the `18789` API
  listener, the bearer and cookie maps and the console Entra locations are removed, with `OPENCLAW_GATEWAY_TOKEN`,
  `OPENCLAW_VERSION`, `OPENCLAW_URL`, `OPENCLAW_PORT`. `infra/local/openclaw/` and `k8s/apps/openclaw.*` are
  removed. `.data/openclaw/runtime` and the Docker volume `doublea_openclaw` stay on disk (volumes are never deleted).
- **Makefile**: `agentic-up`, `agentic-down`, `openclaw-logs`, `openclaw-ui` are removed (step 2 adds the OCE
  targets). `sandbox-image` builds Codex from npm `@openai/codex@$(CODEX_VERSION)` (0.177.4).
- **Docs**: specs, service docs and docs-site say chat and plan runs go to OpenClaw Enterprise (R88), not connected
  yet; Codex is unchanged. Older requirements and plans get "superseded by R88" notes; history is not rewritten.

- [x] infra, Makefile, env, scripts, sandbox build, k8s (nginx -t ok, compose config ok)
- [x] oce-svc code and tests (runner key migration c4e1a7b90d52 applied, `runners/oce.py`, model router, `models.sync`,
      status; 86 tests)
- [x] work-svc code and tests (console gate, settings hook, schema; 253 tests)
- [x] specs, service docs, aidlc notes, docs-site (EN + JA); `pnpm docs:sync` (no R88 failures left in docs:check)
- [x] stop and remove the `doublea-openclaw` container; ingress recreated; network `doublea_openclaw_edge` removed
- [x] adversarial review of the removal (wf_ac8334c1-5a2: 28 findings, 26 confirmed, in-scope ones fixed: doc anchors,
      state/plan notes, runner seam test, quiet NotConnected log, sandbox copies Codex helpers, exact version check);
      no `openclaw` left outside history, R88 notes, migrations and the attic. oce-svc 90 tests, work-svc 253.
- [x] build the sandbox image from npm once (done in step 2, 2026-12-17)

## Step 2: run OpenClaw Enterprise locally

Needs the user's OK for each install and for Docker Desktop memory (see the evaluation). `occ dev up` on k3d,
Kubernetes-only profile (OpenShell needs an AMD64 Linux host). Source checkout in `.data/oce/` (git-ignored).
User OK on 2026-12-17 ("Yes, go ahead") for the downloads, the k3d cluster and the AGENTS.md rule change.

- [x] `make oce-tools` (`scripts/oce-tools.sh`): k3d v5.8.3, helm v3.19.2, kubectl v1.35.0 into `.tools/bin`, each
      checked against its published sha256; no global install, global kubectl untouched
- [x] `make oce-src` (`scripts/oce-src.sh`): clone at `96bbb2537e33`, `bin/occ` built with Go 1.27.4, modules and
      cache in `.data/oce/go`
- [x] `make oce-up` (`scripts/oce-up.sh`): first `occ dev up` (cluster `occ-dev-doublea`: occ requires the
      `occ-dev-` prefix; API 127.0.0.1:3000, browser 8443, k8s API 6443; state in `.data/oce/state`). Up on 2026-12-17
      after three tries: (1) Docker VM 7.65 GiB → runtime build stopped (Node heap 3110 of 4352 MB); the user raised
      Docker Desktop to 12 GiB. (2) k3d node resolver 192.168.65.254 (Docker Desktop VM) unreachable from the k3d
      network → every pull stalled; `k3d` value gives the same. (3) Node resolver 1.1.1.1 → up; `oce-up.sh` now
      defaults `OCE_K3D_DNS_RESOLVER=1.1.1.1` on macOS. occ rolled back failed tries itself (no leftovers). Published
      images (newest `e4d5307a3d03`, Dec 10) not used: 201 commits older, missing the chat-delivery fix.
- [x] `make oce-check` (`scripts/oce-check.sh`): Console 200 over HTTPS with OCE's CA, admin password sign-in 200
      (session, then sign-out), OCC API `/installation` 200 with the service key. No secret printed.
- [x] `make oce-key` (`scripts/oce-key.sh`): bootstrap service key checked against OCC, saved in `.env` as
      `OCC_URL` + `OCC_API_KEY` (never printed). Renewal: `occ service-key create ... --out FILE`, then
      `OCC_KEY_FILE=FILE make oce-key` (the Console cannot issue keys)
- [x] sandbox image rebuilt from npm `@openai/codex@0.177.4` (2026-12-17: `codex-cli 0.177.4`, helpers incl.
      `codex-code-mode-host`, `codex-resources/bwrap`, uid 1000)
- [x] review of step 2 (wf_34e0dd1a-2b6, 3 lenses): fixed — `oce-up` kept overwriting a renewed key (oce-key now
      keeps a working key), key on argv in oce-check and password on argv in oce-db (now env), restart path
      re-checks node DNS, leftover-state and running-occ guards, oce-down needs state.json (scripts/oce-down.sh),
      oce-console reads browserOrigin, tools check without SIGPIPE, NON_AGENTIC shell-over-.env like uv
- [ ] AGENTS.md and specs/local-dev.md: the k3d exception for OCE (specs/local-dev.md and Makefile header done;
      the AGENTS.md edit was blocked by the permission check and waits for the user's explicit approval)
- [x] Make targets `oce-tools oce-src oce-up oce-key oce-down oce-destroy oce-console oce-pods`; `agentic-off`
      also pauses OCE; docs (`services/oce-svc/docs/oce.md` "Run it locally", `.env.example` OCE_* ports)
- [x] Deploy note per environment: `specs/deploy.md` "OpenClaw Enterprise by environment" and docs-site
      `config/oce` (EN + JA), from research wf_0d4a11e4-3ce (3 areas, each adversarially verified)

## Step 3: integrate oce-svc with OCE

Design from wf_991fbd70-e86 (OCE source research): runs → OCC `POST /agents/:id/chat`, workspace → Namespace,
OpenAI key → Credential Source, models and efforts → Configurations, console through OCC. Full design:
[r88-step3-design.md](r88-step3-design.md). The runner key stays `oce` (step 1), not `openclaw` as the design says.

### Live probe (2026-12-17, local OCE, workspace `doublea`, scratch script, nothing kept)
- Proven: `POST /namespaces {"name":"dw-…"}` → `provisioning`, `ready` after 1 s; list items have `id name status
  createdAt`. `POST …/credential-sources {"name":"openai","type":"static","secret":…}` → 201 (`id state ref …`, no
  secret back). `POST …/configurations {"kind":"agent","values":…}` with the design's values (gateway block, provider
  `dw` + `${OCE_MODEL_API_KEY}`, `compat`, `thinkingDefault`, `utilityModel ""`, `skipBootstrap`, tools `minimal` +
  deny list + `exec.security deny`) → 201, `generation` 1. `POST …/agents` with `executionMode embedded`,
  `harnessAuth {method: credential_source, sourceId}`, `credentialSources [{sourceId}]` → 201. `POST …/deploy
  {"development":true}` → 202, `data.id` = `rev_…`; `GET …/deployments/{rev}` → `data.status`
  queued|running|succeeded|failed, `data.error {code, message, data.runtimeFailure.cause {kind, detail}}`.
- Deploy reached the startup model check in 19 s and failed: `RUNTIME_MODEL_PROBE_FAILED`, cause `PROBE_STATUS` /
  `billing`. Direct check: OpenAI answers 429 `insufficient_quota` / `credit_balance_exhausted` for this workspace key
  (the key is valid, `GET /models` 200, both enabled models listed). So no chat turn could be tested yet.
- Cleanup facts: `POST …/agents/{id}/stop` takes NO body (a `{}` body → 400). `DELETE …/agents/{id}` → 202 (async);
  `DELETE …/configurations/{id}` → 409 `RESOURCE_CONFLICT` until the Agent is gone (~6 s), then 204;
  `DELETE …/credential-sources/{id}` → 204. Namespace `dw-livecheck` kept (deleted names stay reserved).
- Still unverified (needs OpenAI credits): chat SSE and tool-call shapes, whether a stopped tool call is kept in the
  session (label vs replay), tool-name clashes, history across revisions, redeploy outage.

### Frozen interfaces (build in parallel against these)
- `app/utils/occ.py`: `OccError(status, code, message, request_id)` (message never holds a key);
  `NotConnected(OccError)` (no OCC_URL/OCC_API_KEY, or connect error: "OpenClaw Enterprise is not reachable (make
  oce-up)"); `client() -> Occ` (cached; `use_transport(t)` for tests resets it). `Occ.request(method, path, body=None)`
  unwraps `{data}` (204 → None), raises OccError on other statuses with the OCC envelope `{error:{code,message},
  meta:{requestId}}`; `get/post/patch/delete`; `post(path)` with no body sends none. `Occ.chat(agent_id, body)`:
  async iterator of parsed SSE `data:` JSON events, returns at `[DONE]`; non-200 → OccError; `{"error":…}` event →
  OccError(200, "AGENT_ERROR"); closed without `[DONE]` → OccError(502, "STREAM_CUT"). `Occ.health()` →
  `{"ok": bool, "installation_id"?: str, "error"?: str}` (GET /installation, 5 s).
- `app/utils/models.py`: `Route` gains `agent_id: str | None`, `requested_effort: str | None`, `lease: str | None`,
  `ws_key: str | None`. `route(workspace_id, model, effort, *, runner=None, lease=None)`: for `runner == "oce"` it
  calls `occ_agents.acquire(...)` and fills those. `async release(route)` ends the lease (no-op without one).
  Generation stays Redis `oce:settings-gen:<ws>` (`forget`).
- `app/utils/occ_resources.py` (pure): `ws_key(workspace_id | None) -> str` ('env' or the uuid), `namespace_name(ws_key)`
  (`dw-<32 hex>` / `dw-env`), `agent_name(model, effort)` (`dw-<model>-<effort|none>`), `variant_values(model, effort,
  base_url) -> dict`, `key_fp(key, base_url)`, `conf_fp(values)`.
- `app/utils/occ_sync.py`: `async sync_workspace(ws_key, conf=None) -> dict` (`{namespace, changed, models,
  deploying}`; writes Namespace/Source/Configurations/Agents, schedules deploys in the background, never waits for
  one), `async drop(ws_key)`, `async reconcile_loop()`.
- `app/utils/occ_agents.py`: `async acquire(ws_key, conf, model, effort, lease, on_deploy=None) -> (agent_id, model,
  effort)`; `async release(agent_id, lease)`; `async status(ws_key) -> list[dict]`; `async idle_loop()`.
- `app/runners/oce.py`: `execute(ctx)` (uses `ctx.route.agent_id`), `complete(instructions, text, route) -> str`,
  `explain(err) -> str`, `run_tool` unchanged, `WIRE = {"web_search": "doublea_web_search"}`, `NotConnected` kept
  (alias of `occ.NotConnected`). `features/tools.py`: `ToolSpec.chat()`.
- `system.status(workspace_id=None)`: keeps `oce, sandbox_image, openai_key_fallback, workers`; `oce` becomes
  `{connected, occ_url, health, installation_id?}`; adds `slots {max, running}`, `models` (from settings),
  `agents` (this workspace only). work-svc `GET /agentic/status` passes the caller's workspace id.
- Settings (.env): `OCC_URL`, `OCC_API_KEY`, `OCE_MAX_RUNNING_AGENTS=2` (12 GiB VM), `OCE_VARIANT_IDLE_S=1800`,
  `OCE_DEPLOY_WAIT_S=300`, `OCE_DEPLOY_TIMEOUT_S=900`, `OCE_CHAT_HISTORY=label` (`replay` fallback),
  `OCE_RECONCILE_S=600`.

### Step 3 checklist
- [x] OCC client + fake OCC + client tests
- [x] tables `oce.occ_namespaces`, `oce.occ_agents` (Alembic), resources, sync, variants (acquire/release/idle),
      `models.sync` pushes to OCE, lifespan loops
- [x] runner (chat SSE, tool loop with approvals, live control, history bootstrap, replay), `complete`, `explain`,
      `ToolSpec.chat()`, execute.py lease release, registry status + enhance
- [x] work-svc `/agentic/status` passes the workspace; comments
- [x] docs: oce.md, api docs, specs, docs-site rpc-oce EN+JA, .env.example
- [x] tests green (oce-svc 193, work-svc 255), lint, line limits, import and lifespan checks (2026-12-17)
- [x] adversarial review of the step 3 code (2026-12-17): 34 findings, all confirmed by a verifier:
      [r88-step3-review-findings.md](r88-step3-review-findings.md)
- [x] fix the review findings: all 34 fixed or gone with removed code in the R90 build (2026-12-17; table in the
      integrator's report, tests added; oce-svc 363 passed, work-svc 294 passed)
- [x] live: migration `63f29630ca85` applied; a real workspace synced into OCE (Namespace `dw-01a27ee6…`, Source,
      one Agent per enabled model and effort); removing the key cleared Source and Agents again. Found and fixed
      on the real database: a partial save hit NOT NULL (`occ_store.save_ns` / `save_agent` now update first).
- [ ] live: one chat turn through OCE. Blocked: the workspace's OpenAI account has no credits (deploy fails at
      OCE's model check, `RUNTIME_MODEL_PROBE_FAILED` / `billing`; OpenAI answers 429 `insufficient_quota`).
