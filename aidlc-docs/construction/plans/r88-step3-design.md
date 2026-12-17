# R88 step 3 design: oce-svc on OpenClaw Enterprise (draft, 2026-12-17)

From workflow wf_991fbd70-e86 (OCE source read at openclaw/openclaw-enterprise main, each answer checked against the
cited lines). Written before the user asked to remove every OpenClaw source first, so where it says runner key
`openclaw` or `runners/occ.py`, step 1 decided runner key `oce` and the seam `runners/oce.py`.

## Chat path

A new module, services/oce-svc/app/runners/occ.py, replaces runners/openclaw.py. In execute.py, RUNNERS["openclaw"] now points to occ.execute. The stored runner value "openclaw" stays, because OCE Agents still run the OpenClaw harness. So harness_profiles and runs need no migration, and HarnessIn keeps ^(openclaw|codex)$.

ENDPOINT: POST {OCC_URL}/agents/{ctx.route.agent_id}/chat
- Headers: only x-api-key: <OCC_API_KEY> and content-type: application/json.
- No model field (OCC accepts only "openclaw" and rewrites it), no x-openclaw-* headers, no query string.
- httpx timeouts: connect 10 s, read 660 s (no bytes flow while the model works). Each request has a 600 s server deadline and a 20 MiB body limit. Never auto-retry.

FIRST REQUEST OF A RUN:
{"stream":true,
 "user":"dw1-"+sha256(ctx.session_key).hexdigest()[:60],
 "messages":[
   {"role":"system","content":ctx.prompt.system},
   <history bootstrap>,
   {"role":"user","content":ctx.prompt.input}],
 "tools":[ToolSpec.chat() ...],
 "tool_choice":"auto"}
- The user label is at most 128 bytes. ctx.session_key stays ws:<ws>:agent:<key>:<conversation|run>, so one Gateway session per conversation, as today.
- Layers 1-6 become the system message; layer 7 becomes the user message.
- History bootstrap runs only when Redis SET NX oce:occ:seen:<revision_id>:<label> is new and the conversation has earlier runs. It adds the last 20 succeeded runs of the same trigger.conversation from oce.runs as user/assistant pairs. This covers a model/effort switch (a different Agent) and a redeploy, because OCC does not carry history across revisions.
- tools and tool_choice are left out when the run has no tools.

AFTER TOOL CALLS (same label; system and tools are re-sent every request, because client tools and extraSystemPrompt apply per request):
"messages":[system,
  {"role":"assistant","content":"","tool_calls":[{"id":"call_x","type":"function","function":{"name":"issues_get","arguments":"{...}"}}]},
  {"role":"tool","tool_call_id":"call_x","content":"<json.dumps(result)>"}, ...]
- The assistant tool_calls are re-sent because nobody has verified that the stopped turn is saved in the transcript. The native runtime flattens them into history text, and the last tool entry is the current message.
- Queued or mid-answer messages, and resume after pause, are sent as {"role":"user","content":text}, or "Continue where you stopped.".
- Setting OCE_CHAT_HISTORY=replay sends no user label and the full run transcript every request. Use it if the live check shows tool turns are not saved.

SSE TO RUN EVENTS (data: lines until [DONE]):
- choices[0].delta.content → ctx.output.append and emit('delta', {text}).
- choices[0].delta.tool_calls[] → assemble per index: id, function.name, and arguments joined from the 256-char slices.
- finish_reason "tool_calls" → for each call: emit tool.call → approval.gate → tool_bridge.call → emit tool.result → next request.
- finish_reason "stop" or "length" → the turn is done. The run ends when no calls are left and the control queue is empty (same loop as today).
- data: {"error":...} after HTTP 200 → GatewayError(explain(msg, model)).
- Stream closed without [DONE] → GatewayError("the reply was cut off (agent redeployed or OCC deadline): send it again").

NON-200 RESPONSES (OCC envelope {error:{code,message},meta:{requestId}} or native {error}):
- 401 "OCC_API_KEY refused: run make oce-key"
- 403 key lacks operate on the Agent
- 404 Agent gone → schedule models.sync
- 501 Compute has no HTTP chat
- 503 Agent stopped or deploying: try again
- 502/504 gateway or deadline
- 408/413 body
explain() (billing, wrong key, 10-minute provider pause; the native runtime is still OpenClaw) moves into occ.py unchanged.

LIVE CONTROL (R55): stop and pause cancel the open request. Aborting does not stop the native turn, but our tools are client-side, so no side effect runs. Mid-answer messages are queued as today.

complete() (prompt enhancer): same endpoint on the default variant Agent. No user label (a new openai:<uuid> session), messages [system, user], no tools, collects delta.content.

execute.py:
- run.started gains agent_id and requested_effort.
- Run.model and Run.effort record the variant actually used.
- models.release(route) runs in finally, ending the in-flight lease.

Lost versus /v1/responses:
- previous_response_id and structured function_call_output: tool results become prompt text "Tool:<id>: ...".
- max_output_tokens, per-request reasoning, parallel_tool_calls: dropped silently by the native schema.
- A single model turn over 600 s fails, even though harness timeout_s can be up to 7200.

## Platform tools

Platform tools stay client function tools, run by oce-svc as today. The verified facts:
- OCC forwards the whole body as {...body, model}.
- The pinned OpenClaw runtime accepts type:function tools with tool_choice auto|none|required|named.
- It ends the run with finish_reason tool_calls.
So the /mcp bridge is not needed for chat or plan runs. It stays only for Codex sandbox runs. A per-run bearer could not reach an OCE Agent anyway: OCC forwards no caller headers, and body fields never become headers.

Changes:
- features/tools.py: ToolSpec.chat() returns {"type":"function","function":{"name","description","parameters"}} and replaces openai(), which is the Responses shape.
- Unchanged:
  - tools.available(run.rules, can_propose_agents) is still the first Cedar filter.
  - Every call still goes through tool_bridge.call with the run token, and work-svc re-checks Cedar with the agent as principal.
  - max_tool_calls is still enforced by ToolCtx.
  - approval.gate (ASK_FIRST, R82/R86: the approval.needed and approval.resolved events, runs.approve) runs between two HTTP requests. Each round trip is its own request with its own deadline, so a pause of up to APPROVAL_TIMEOUT_S (900 s) is safe and holds nothing open.
- Name clashes: a client tool whose name matches a built-in or reserved OpenClaw tool gets 400 "invalid tool configuration".
  - runners/occ.py keeps WIRE = {"web_search": "doublea_web_search"} and maps names out and back.
  - execute.py passes the wire names into the prompt's tool list for openclaw runs.
  - The live check sends the full TOOLS list once to catch any other clash.
- OpenClaw's own tools are denied in every variant Configuration, because Embedded tools could read OCE_MODEL_API_KEY:
  "tools":{"profile":"minimal","deny":["group:runtime","gateway","browser","canvas","nodes","cron","sessions_spawn","sessions_send","web_search","web_fetch"],"exec":{"security":"deny"}}
  Setting exec security also stops OCC from defaulting tools.exec to full.
- No mcp.servers and no plugin release in the Configuration:
  - Raw MCP needs a public HTTPS:443 endpoint plus secretBindings.
  - Imported plugins require dedicated mode.
- What remains: the per-run-key /mcp pattern exists only for Codex.

## Model and effort

OCC fixes model and effort per Agent revision:
- model must be omitted or "openclaw"; OCC rewrites it to openclaw:<target>.
- x-openclaw-model is rejected and reasoning_effort is dropped.
- One provider per Agent, and target selection is fixed.

So the unit is one OCE Agent per (workspace, model, effort) "variant", each with its own Configuration. There is no per-run config patch: that would mean a new revision plus a Recreate outage every run.

VARIANT CONFIGURATION (Embedded):
{"gateway":{"mode":"local","bind":"lan","http":{"endpoints":{"chatCompletions":{"enabled":true}}}},
 "models":{"providers":{"dw":{"api":"openai-responses","baseUrl":"<ws base_url or https://api.openai.com/v1>","apiKey":"${OCE_MODEL_API_KEY}",
   "models":[{"id":"gpt-5.6-terra","name":"gpt-5.6-terra","reasoning":true,"compat":{"supportedReasoningEfforts":["low","medium","high"],"reasoningEffortMap":{"off":"none"}}}]}}},
 "agents":{"defaults":{"model":{"primary":"dw/gpt-5.6-terra"},
   "models":{"dw/gpt-5.6-terra":{"agentRuntime":{"id":"openclaw"}}},
   "modelPolicy":{"allow":["dw/gpt-5.6-terra"]},
   "thinkingDefault":"medium","utilityModel":"","skipBootstrap":true}},
 "tools":{...deny list above...}}
Rules:
- The provider is always the custom id "dw". Embedded gives custom providers OCE_MODEL_API_KEY; "openai" would pick up the Installation default URL.
- Every model needs agentRuntime.id.
- There are no agents.entries, so the chat target is "main". Two or more entries without systemAgent give 501.
- Effort none → thinkingDefault "off", plus reasoningEffortMap off→none. Embedded keeps compat.* as written.
- Models without efforts get no reasoning and no thinkingDefault.
- utilityModel "" stops up to 40 recap calls per session per hour.
- No $include and no literal key. Values stay far below 1 MiB.

RUN-TIME CHOICE (utils/occ_agents.acquire, called from models.route for runner openclaw). pick() still picks the enabled (model, effort). Then:
1. The variant is running → use it.
2. There is a free slot (running < OCE_MAX_RUNNING_AGENTS) → deploy it, emit agent.deploying, and wait up to OCE_DEPLOY_WAIT_S (300).
3. Otherwise stop the least-recently-used running variant with no run in flight, then deploy.
4. Everything is busy, or the wait timed out → use a running variant of the same workspace (same model first). run.started shows what was used, plus requested_model and requested_effort. If none is running → ModelUnavailable "all agent slots are busy: try again".

Supporting rules:
- In-flight runs live in the Redis ZSET oce:occ:busy:<agent_id> (run_id → expiry), so a stop or redeploy never cuts a running chat.
- Idle variants stop after OCE_VARIANT_IDLE_S (1800).
- The workspace default variant (default_model + default_effort) is deployed on key save and kept warm while slots allow.
- web_search (runner "tool") and Codex runs keep full per-run model, effort and key, with no OCC involved.

POD COST:
- Each Embedded Agent is one Gateway+Harness pod requesting 2560Mi (limit 4Gi).
- The OCC control plane (API, worker, Postgres at 128Mi requests each), k3s and Envoy take about 1 GiB.
- The 7.65 GiB Docker VM also runs Postgres, Redis, Neo4j (~1 GB), MinIO, and up to 4 GiB per Codex sandbox run.
So set OCE_MAX_RUNNING_AGENTS=1 locally: one warm variant, and an effort switch waits for a deploy. Use 2 at a 12 GiB VM and 3 at 16 GiB.

## Key sync

This replaces the utils/models.py file writer: providers.json5, agent-models.json5, policy.json5, keys.json, gens.json, .lock, SETTLE_S, DENY_ALL, $include and hot reload. It also replaces features/model_sync.py internals. The models.sync RPC name and params stay; work-svc settings.py only renames _push_to_openclaw to _push_to_oce.

STATE (oce schema, Alembic: make oce-migrate-new m="occ resources"; ORM in app/models/occ.py):
- oce.occ_namespaces: ws_key text PK (workspace uuid or 'env'), namespace_id, credential_source_id, key_fp, updated_at.
- oce.occ_agents: id uuid PK, ws_key, model, effort ('' = none), configuration_id, conf_fp, agent_id unique, deployed_revision_id, deployed_fp, state (stopped|deploying|running|failed), error, last_used_at; unique(ws_key, model, effort).
- key_fp = sha256(key|base_url)[:16]. oce-svc never stores the key.

GENERATION GUARD:
- gens.json becomes Redis INCR oce:occ:gen:<ws>; models.forget bumps it.
- Writes happen under the per-workspace lock oce:occ:lock:<ws> (SET NX EX 120). The gen is re-checked before each OCC write batch; if it moved → Stale → read again (same as today).

sync_workspace(ws) (called by models.sync, run start and reconcile):
1. Read secrets.openai_key with no cache. No key, no enabled model, or env fallback → drop:
   - POST /namespaces/{ns}/agents/{id}/stop, then DELETE .../agents/{id} (202).
   - DELETE .../configurations/{id}; retry on 409 until the Agent is gone.
   - DELETE .../credential-sources/{cs} (204; on 409, the next reconcile retries).
   - Keep the Namespace: deleted names stay reserved by a tombstone.
2. Namespace: POST /namespaces {"name":"dw-<32 hex>"} → ns_…. The .env fallback uses "dw-env".
   - Poll GET /namespaces/{ns} until data.status=="ready". "failed" is final: report it.
   - After a crash, adopt an existing dw-* name from GET /namespaces.
3. Credential Source: POST /namespaces/{ns}/credential-sources {"name":"openai","type":"static","secret":"<key>"} → cs_…. This is plain static with no provider_preset, as Embedded requires.
   - key_fp changed → PATCH /namespaces/{ns}/credential-sources/{cs} {"secret":"<key>"} and mark every deployed variant stale. The running Gateway keeps the old key until a redeploy.
4. For each enabled (model, effort):
   - Configuration: POST /namespaces/{ns}/configurations {"kind":"agent","values":<variant values>}, or PATCH {"values":…,"expectedGeneration":n} when conf_fp changed (409 → re-read).
   - Agent: POST /namespaces/{ns}/agents {"name":"dw-<model>-<effort>","configurationId":"cfg_…","executionMode":"embedded","harnessAuth":{"method":"credential_source","sourceId":"cs_…"},"credentialSources":[{"sourceId":"cs_…"}]}. Native IAM grants the Agent operate on the Source at deploy.
5. Variants no longer enabled → stop, then delete the Agent, then delete the Configuration.
6. Deploy queue (background task, debounced 5 s per workspace; waits up to 120 s for oce:occ:busy of that Agent to empty):
   - POST /namespaces/{ns}/agents/{id}/deploy {"development":true} → 202 {data:{id:"rev_…"}}.
   - Poll GET .../agents/{id}/deployments/{rev} every 2 s until succeeded or failed (ceiling OCE_DEPLOY_TIMEOUT_S 900), then confirm GET .../agents/{id} activeRevisionId==rev.
   - failed → state failed with data.error.code/message (for example, the startup probe found no credits). This shows in system.status and in run errors.
   - Only the default variant and running variants are redeployed. Stale stopped variants deploy on next use.
- models.sync returns right away with {"namespace":ns,"changed":bool,"models":[…],"deploying":[…]}, so work-svc's 15 s RPC timeout is never spent on a deploy.

LOOPS (oce-svc lifespan, only when agentic):
- reconcile_loop: every 600 s (5 s doubling while work-svc or OCC is down), sync every ws_key in occ_namespaces plus dw-* namespaces from GET /namespaces.
- idle_loop: every 60 s, stops idle variants.
- OCC unreachable → ModelUnavailable "OpenClaw Enterprise is not reachable (make oce-up)". The settings save in work-svc still succeeds.

NEW MODULES (each ≤500 lines):
- utils/occ.py: client, envelope, errors, SSE.
- utils/occ_resources.py: pure builders for names, values and fingerprints.
- utils/occ_agents.py: acquire/release, busy ZSET, LRU, deploy queue, idle loop, status().
- utils/models.py shrinks to the settings read, pick and route. Route keeps model, effort, api_key and base_url, and adds agent_id, requested_effort and lease.

## Status and model list

features/registry.py: system.status(workspace_id: str | None = None). work-svc features/agents.py GET /status passes the caller's workspace_id, so a member never sees another workspace's agents.

The OSS GET /healthz and GET /v1/models calls are gone: OCC exposes neither.

Health:
- GET {OCC_URL}/installation with x-api-key, 5 s timeout.
- 200 → occ_health "ok" plus installation_id.
- 401 → "OCC_API_KEY refused (make oce-key)".
- Connect error → "unreachable: … (make oce-up)".

Agents:
- Read from oce.occ_agents for that workspace (or 'env' for the .env fallback).
- Refreshed live with GET /namespaces/{ns}/agents/{id} (activeRevisionId, desiredRuntimeState), at most 10 calls.

Models: built from our own settings (workspace_conf: the enabled models, their efforts and the default), never from the gateway.

Shape:
{"occ_url":"http://127.0.0.1:3000","occ_health":"ok","installation_id":"…","execution_mode":"embedded",
 "sandbox_image":"doublea-sandbox:0.177.4","openai_key_fallback":false,"workers":4,
 "slots":{"max":1,"running":1},
 "models":[{"id":"gpt-5.6-terra","efforts":["low","medium","high"],"default_effort":"medium","default":true}],
 "agents":[{"model":"gpt-5.6-terra","effort":"medium","agent_id":"agt_…","namespace_id":"ns_…","state":"running","revision":"rev_…","error":null,"in_flight":0,"last_used_at":"…"}]}
- The keys openclaw_url, openclaw_health and openclaw_agents are removed.
- docs-site api/rpc-oce.mdx and rpc-oce.ja.mdx are updated.
- agents.enhance_prompt calls occ.complete(enhancer.INSTRUCTIONS, text, route.agent_id) on the default variant from models.route(ws, None, None).

Overall state: this is a design only; no repo file was changed. Implementation waits for the OKs in needs_ok.

## Console and sign-in

OCC has no trusted-header SSO: identity comes only from its own session cookie or a service key. So the R42 setup (nginx auth_request to work-svc, x-doublea-user to the gateway) cannot front OCC, and the OSS Control UI goes away with the gateway.

DESIGN (v1, local):
1. Retire the workspace-admin OpenClaw console (needs OK; R42 changes). Remove:
   - work-svc features/console_gate.py and its public paths
   - CONSOLE_URL
   - the Entra "console" callback
   - the Cedar action openclaw.console
   - the nginx openclaw.doublea.localhost server and the :18789 listener
   Workspace admins already manage everything they need in DoubleA: key, models and efforts in Organization settings, and runs, approvals and history in the app. This also ends the cross-workspace exposure of the one shared console.
2. The OCC Console is an operator tool (platform admins only).
   - URL: https://console.occ-dev-doublea.oce.localhost:8443/console/ (127.0.0.1 only; *.localhost resolves here; the self-signed CA is .data/oce/state/browser-ca.crt; curl --cacert, or the user trusts it in Keychain).
   - Login: OCC email/password, admin@development.openclaw.invalid, with the password in .data/oce/state/initial-admin-password.
   - `make oce-console` prints the URL, the CA path and the password FILE path, never the password.
   - It shows Namespaces dw-<ws>, Agents, deployments, Credential Sources (no secret values) and HTTP chat sessions.
   - Chat transcripts are readable by anyone with operate on the Agent, which means operators only.
3. The native per-Agent UI (agentNativeAdmin) stays off, which is the default.

PRODUCTION FOLLOW-UP (not possible locally: OIDC needs https on 443 with DNS hosts, a single controller, PostgreSQL and native IAM):
- Entra as a flat OIDC provider using the tenant v2 issuer https://login.microsoftonline.com/<tenant>/v2.0.
- SCIM from work-svc (needs the flat provider, auth.passwordSignIn recovery-only and OCC_SCIM_ANCHOR=oid).
- Per workspace, iam.roleBindings {group: ws-<slug>-admins, role: ws_admin (agent read/operate/administer + namespace read), scope: {namespace: dw-<ws>}} plus enrollment.groupMappings. This is static config, so each new workspace needs a restart unless pre-declared.
- Then agentNativeAdmin with sessionMode host-only-exchange.

NON_AGENTIC=TRUE:
- scripts/oce-up.sh refuses to start OCE.
- `make agentic-off` also runs `make oce-down` (k3d cluster stop, data kept), so the Console and API ports are closed.
- oce-svc already refuses every route and starts no reconcile or idle loop.
- work-svc _push_to_oce returns early.
- No DoubleA page links to OCE, and the frontend gets no new UI.

## Local dev

Compose keeps postgres, redis, neo4j, minio and the ingress; the openclaw service is removed. OCE runs on a local k3d cluster created by the OCE checkout's `occ dev up` with the default profile: Kubernetes Compute, Kubernetes control plane, Sandbox none. Embedded OpenClaw works on that profile; OpenShell stays off on Apple Silicon.

PATHS (all inside the repo and already git-ignored by .data/ and .tools/):
- .data/oce/src: clone of https://github.com/openclaw/openclaw-enterprise at OCE_COMMIT=96bbb2537e33e623423a412915b837543786dcf5 (the commit the research verified), detached HEAD.
  - occ is built with `go build -trimpath -o bin/occ ./cmd/occ`, using GOPATH, GOMODCACHE and GOCACHE under .data/oce/go and GOTOOLCHAIN=local. The local Go 1.27.4 is fine and nothing lands in ~/go.
- .data/oce/state: OCC_DEVELOPMENT_STATE_DIRECTORY. It must not exist before the first up, and it is durable, unlike the default TMPDIR. It holds initial-admin-password, initial-admin-service-key.json, kubeconfig, browser-ca.crt and state.json.
- .tools/bin: repo-local k3d 5.8.3, helm 3.19.2 and kubectl 1.35.0 (the versions OCE pins). They go first on PATH only inside OCE targets. The global kubectl 1.29.2 is untouched, and so is ~/.kube/config (k3d is created with --kubeconfig-update-default=false).

IMAGES:
- From a checkout, occ dev up builds the controller and runtime images from the pinned commit, so both come from one commit (R88).
- Optional .env OCE_CONTROLLER_IMAGE / OCE_RUNTIME_IMAGE (@sha256) map to OCC_DEVELOPMENT_CONTROLLER_IMAGE / OCC_KUBERNETES_RUNTIME_IMAGE and skip the build. This works only when their org.opencontainers.image.revision label equals OCE_COMMIT. Today's published stable image is 338537b, so not yet.

PORTS (127.0.0.1 only; all free on this Mac; fixed when the cluster is created):
- OCC API over plain http: 3000 (OPENCLAW_DEV_PORT).
- Console and Agent hosts over https: 8443 (OCC_DEVELOPMENT_BROWSER_PORT).
- k3d API: 6443 (OCC_DEVELOPMENT_KUBERNETES_API_PORT).
oce-svc on the host calls http://127.0.0.1:3000. Agents only need public HTTPS:443 egress to OpenAI.

MAKEFILE (replaces agentic-up, agentic-down, openclaw-logs and openclaw-ui):
- oce-tools: scripts/oce-tools.sh downloads the pinned k3d, helm and kubectl into .tools/bin and checks their published sha256. Runs only after the user's OK.
- oce-src: scripts/oce-src.sh clones or fetches OCE_COMMIT and builds bin/occ.
- oce-up (env, oce-src) runs scripts/oce-up.sh:
  - Refuses when NON_AGENTIC=TRUE, or when k3d, helm or kubectl is missing (prints the oce-tools hint and never installs).
  - If .data/oce/state/state.json exists: k3d cluster start <cluster name from state.json>, then wait for GET /installation 200.
  - Otherwise: env OPENCLAW_DEV_PORT=$OCE_API_PORT OCC_DEVELOPMENT_BROWSER_PORT=$OCE_BROWSER_PORT OCC_DEVELOPMENT_KUBERNETES_API_PORT=$OCE_K8S_API_PORT OCC_DEVELOPMENT_STATE_DIRECTORY=$PWD/.data/oce/state OCC_DEVELOPMENT_KUBERNETES_CLUSTER=occ-dev-doublea (occ requires the occ-dev- prefix) OCC_DEVELOPMENT_COMPUTE_DRIVER=kubernetes OCC_DEVELOPMENT_SANDBOX_DRIVER=none OCC_DEVELOPMENT_STARTUP_TIMEOUT_SECONDS=1800 [OCC_DEVELOPMENT_K3D_DNS_RESOLVER=$OCE_K3D_DNS_RESOLVER] PATH=.tools/bin:$PATH .data/oce/src/bin/occ dev up
  - Then runs scripts/oce-key.sh.
- oce-down: `k3d cluster stop` (pause; data kept).
- oce-destroy: requires CONFIRM=1, then runs the exact cleanup command OCE prints: env OCC_DEVELOPMENT_COMPUTE_DRIVER=kubernetes OCC_DEVELOPMENT_SANDBOX_DRIVER=none OCC_DEVELOPMENT_STATE_DIRECTORY=$PWD/.data/oce/state .data/oce/src/bin/occ dev down. That deletes only this k3d cluster, its k3d-<cluster>-images volume and the state dir, never a doublea_* volume. Built images stay.
- oce-key: scripts/oce-key.sh.
- oce-console: prints the URL, CA, admin email and password file path.
- oce-pods / oce-logs: kubectl --kubeconfig .data/oce/state/kubeconfig get pods -A; logs -n oce-system -l app.kubernetes.io/instance=openclaw-enterprise --all-containers --prefix -f (the label is a best guess).
- oce-live-check: OCE_LIVE=1 pytest tests/test_occ_live.py.
- agentic-up = env oce-up oce-migrate (prints the Console URL); agentic-down = oce-down; agentic-off also runs oce-down.

KEY BOOTSTRAP (scripts/oce-key.sh; the key is never printed or put on a command line):
1. Read .data/oce/state/initial-admin-service-key.json ({"data":{"key":"occ_…"}}) with python3 json.
2. Verify with: printf 'x-api-key: %s\n' "$key" | curl -fsS -o /dev/null --header @- "$OCC_URL/installation"
3. Rewrite .env through a 0600 temp file: drop the old OCC_API_KEY line, append the new one, then mv.
4. Print only "OCC_API_KEY updated in .env (bootstrap key: expires 30 days after occ dev up)".
KEY_FILE=<path> accepts a key issued later in the Console.

.env.example (replaces OPENCLAW_VERSION, OPENCLAW_PORT, OPENCLAW_URL, OPENCLAW_GATEWAY_TOKEN and CONSOLE_URL):
OCE_COMMIT=96bbb2537e33e623423a412915b837543786dcf5
OCE_API_PORT=3000
OCE_BROWSER_PORT=8443
OCE_K8S_API_PORT=6443
OCE_K3D_DNS_RESOLVER=
OCE_CONTROLLER_IMAGE=
OCE_RUNTIME_IMAGE=
OCC_URL=http://127.0.0.1:3000
OCC_API_KEY=   (made by make oce-key)
OCE_EXECUTION_MODE=embedded
OCE_MAX_RUNNING_AGENTS=1
OCE_VARIANT_IDLE_S=1800
OCE_DEPLOY_WAIT_S=300
OCE_DEPLOY_TIMEOUT_S=900
OCE_CHAT_HISTORY=label

oce-svc config.py: adds occ_url, occ_api_key, oce_execution_mode, oce_max_running_agents, oce_variant_idle_s, oce_deploy_wait_s, oce_deploy_timeout_s and oce_chat_history. It drops openclaw_url, openclaw_gateway_token, openclaw_agent and openclaw_runtime_dir.

scripts/dev-env.sh drops OPENCLAW_GATEWAY_TOKEN. Nothing random is generated for OCC.

## Sandbox

infra/local/sandbox/Dockerfile: the build stage now gets Codex from the pinned npm package instead of the OpenClaw image. CODEX_VERSION stays 0.177.4. Nothing in the research argues for a change, and OCE's own Codex 0.164.0 does not matter because Codex stays in our sandbox (R54, R87).

# DoubleA code sandbox (R54): one container per Codex run, started by oce-svc (runners/codex.py).
# Codex and its bubblewrap come from the pinned @openai/codex npm package (R88): no gateway image involved.
ARG CODEX_VERSION=0.177.4
FROM debian:trixie-slim AS codex
ARG CODEX_VERSION
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates nodejs npm \
    && rm -rf /var/lib/apt/lists/*
# npm installs only this platform's optional package (@openai/codex-linux-arm64 or -x64 =
# npm:@openai/codex@<ver>-linux-<arch>); its vendor/<triple>/ holds bin/codex and codex-resources/bwrap.
RUN npm install --prefix /opt/codex --no-fund --no-audit --ignore-scripts "@openai/codex@${CODEX_VERSION}" \
    && bin="$(find /opt/codex/node_modules -path '*/vendor/*/bin/codex' -type f | head -1)" && v="${bin%/bin/codex}" \
    && cp "$v/bin/codex" /tmp/codex && cp -r "$v/codex-resources" /tmp/codex-resources \
    && /tmp/codex --version | grep -F "${CODEX_VERSION}" && test -x /tmp/codex-resources/bwrap

FROM debian:trixie-slim
# unchanged: current lines 14-25 (toolchains)
COPY --from=codex /tmp/codex /usr/local/bin/codex
COPY --from=codex /tmp/codex-resources /usr/local/bin/codex-resources
# unchanged: current lines 28-33 (agent user, /work, PATH, CMD codex app-server)

Notes:
- bwrap stays where it is today: next to the binary, at /usr/local/bin/codex-resources/bwrap.
- compose.yaml sandbox service: build.args becomes `CODEX_VERSION: ${CODEX_VERSION:-0.177.4}` (replaces OPENCLAW_IMAGE). The image tag stays doublea-sandbox:${CODEX_VERSION}, and SANDBOX_IMAGE and seccomp.json are unchanged.
- Download: the linux package is about 420 MB unpacked (npm metadata says 420,644,740 bytes for arm64), plus the nodejs/npm debs in the throwaway stage. The final image is about the same size as today.
- Checks:
  - `make sandbox-image`
  - `docker run --rm doublea-sandbox:0.177.4 codex --version` must print 0.177.4
  - `docker run --rm --entrypoint test doublea-sandbox:0.177.4 -x /usr/local/bin/codex-resources/bwrap`
  - one real code run
- In the same change, fix services/oce-svc/docs/codex.md:9, 14 and 23. The schema command becomes `docker run --rm --network none -v $PWD/out:/out --entrypoint codex doublea-sandbox:<ver> app-server generate-json-schema --out /out`.

## Tests

UNIT TESTS (no network; part of `make test`):

- tests/fake_occ.py: an httpx.MockTransport over in-memory state. utils/occ.py takes an injectable transport. It implements:
  - POST/GET /namespaces, with status going provisioning → ready.
  - credential-sources POST/PATCH/DELETE (409 while referenced).
  - configurations POST/PATCH, with generation, 409 on a stale expectedGeneration, and 400 INVALID_REQUEST when a provider apiKey is not ${OCE_MODEL_API_KEY} or when $include appears.
  - agents POST/DELETE/stop/deploy.
  - deployments going queued → running → succeeded or failed.
  - POST /agents/{id}/chat, replaying scripted SSE.
  - Like OCC, it answers 400 to any x-openclaw-* header, any query string, and model ≠ "openclaw".
  - It records every request so tests can assert on bodies.
- test_occ_client.py:
  - {data, meta} unwrap.
  - OccError per status (401, 403, 404, 408, 413, 501, 502, 503, 504).
  - The key never appears in exception text or logs.
- test_occ_runner.py:
  - First request body: system + user, chat-shape tools, tool_choice auto, label dw1-<sha256> of at most 128 bytes, no model field, no x-openclaw headers.
  - Deltas → delta events and ctx.output.
  - tool_calls split into 256-char slices are put back together.
  - finish_reason tool_calls → tool.call / approval / tool.result, then a continuation with assistant tool_calls + role:tool + the same label, with tools and system re-sent.
  - An error event after HTTP 200 → the run fails with explain() text.
  - A stream with no [DONE] → error.
  - stop and pause cancel the request; resume sends "Continue where you stopped."; a mid-answer message is queued.
  - The web_search alias is mapped out and back.
  - Replay mode drops the label and re-sends the transcript.
  - History bootstrap happens only for a label that is new to the revision.
  - complete() returns the text.
- test_chat_approval.py and test_platform_tools.py: the same cases, via occ._run_tool.
- test_occ_errors.py (replaces test_openclaw_errors.py): billing, wrong key and pause hints.
- test_occ_sync.py (replaces test_models.py:93-420):
  - Saving a key creates the Namespace, Source, Configuration and Agent, and deploys the default variant.
  - Values snapshot: provider dw, apiKey ${OCE_MODEL_API_KEY}, agentRuntime.id, exact modelPolicy.allow, thinkingDefault none→off, utilityModel "", zero agents.entries, tools.exec.security deny, no $include.
  - The key string never appears in any Configuration body.
  - Key rotation → PATCH secret + redeploy of the default and running variants only.
  - A model or effort removed → its Agent is deleted, then its Configuration.
  - Key removed → Agents, Configurations and Source deleted; the Namespace is kept.
  - A stale generation causes no OCC write.
  - Two quick syncs → one deploy.
  - Reconcile adopts dw-* namespaces and backs off while work-svc or OCC is down.
  - A failed deploy → state failed with its error code.
- test_occ_agents.py:
  - A running variant is reused.
  - A free slot → deploy and wait.
  - Cap reached → the LRU idle variant is stopped.
  - All busy, or the wait times out → fallback, with requested_effort reported.
  - No stop or redeploy while a run is in the busy ZSET.
  - Idle stop after OCE_VARIANT_IDLE_S.
- test_models.py keeps the pick, env and not-configured tests.
- test_registry.py: system.status against the fake (ok, unreachable, this workspace's variants only, model list from settings).
- work-svc:
  - test_openai_push.py: models.sync still runs on save and remove, and is skipped when NON_AGENTIC.
  - test_cedar.py without openclaw.console.
  - test_entra.py without the console callback.
  - test_console_gate.py deleted.
- Sandbox: `make sandbox-image`, `codex --version` = 0.177.4, the bwrap test -x, and one code run.

ONE LIVE CHECK (tests/test_occ_live.py, skipped unless OCE_LIVE=1; run with `OCE_LIVE=1 make oce-live-check` after `make oce-up`; needs OCC_API_KEY and OPENAI_API_KEY; costs a few cents):
1. Create Namespace dw-livecheck, a Source, one Configuration (cheapest enabled model, effort low) and an Agent.
2. Deploy, and print the seconds until succeeded.
3. Chat with the full DoubleA TOOLS list plus a livecheck_echo tool. Expect no 400 clash and finish_reason tool_calls.
4. Continue with only role:tool and the same label, to record whether the stopped call was saved.
5. Continue with assistant + tool. Expect the echoed value in the reply.
6. PATCH the Configuration and redeploy. Measure the outage, and ask "what did I say before?" to see whether history survives a revision.
7. Delete the Agent, Configuration and Source; keep the Namespace.

It prints only timings and yes/no answers, never the key. Its results set OCE_DEPLOY_WAIT_S, OCE_CHAT_HISTORY and the alias map.

THEN: one app E2E with NON_AGENTIC=FALSE:
- chat with a tool and Ask-before-actions, a plan run, an effort switch, a key rotation and a key removal
- NON_AGENTIC=TRUE: oce-up refuses and oce-svc returns 403
- the localhost:5173 browser check (screenshot + console, NON_AGENTIC first)

## Steps

- [wave0-plan (first, alone)] Write aidlc-docs/construction/plans/r88-oce.md from this design. Freeze the shared interfaces in it: Route.agent_id, Route.requested_effort, Route.lease; async models.release(route); occ_agents.status(ws_key) -> list[dict]; occ.chat_stream(agent_id, body); ToolSpec.chat(). Set aidlc-state.md to R88. After the user OKs: add the requirement lines (retire the R42 console gate, R53 note) and the AGENTS.md k3d exception. (aidlc-docs/construction/plans/r88-oce.md, aidlc-docs/aidlc-state.md, aidlc-docs/inception/requirements.md, AGENTS.md)
- [wave1-A infra and dev tooling (parallel with B1, C, D)] A1: sandbox Dockerfile from @openai/codex@${CODEX_VERSION}; compose sandbox build arg CODEX_VERSION. (infra/local/sandbox/Dockerfile, infra/local/compose.yaml)
- [wave1-A infra and dev tooling (parallel with B1, C, D)] A2: remove the openclaw service, the openclaw_edge network, the openclaw volume declaration, and the ingress token env and :18789 port. Remove the console server, API listener, maps and console Entra locations from the ingress template. Delete openclaw.json5. (infra/local/compose.yaml, infra/local/ingress/templates/default.conf.template, infra/local/openclaw/openclaw.json5)
- [wave1-A infra and dev tooling (parallel with B1, C, D)] A3: Makefile OCE targets (oce-tools, oce-src, oce-up, oce-down, oce-destroy, oce-key, oce-console, oce-pods, oce-logs, oce-live-check; agentic-up/down/off rewired). New scripts. .env.example OCE/OCC keys. dev-env.sh without OPENCLAW_GATEWAY_TOKEN. (Makefile, scripts/oce-tools.sh, scripts/oce-src.sh, scripts/oce-up.sh, scripts/oce-key.sh, scripts/oce-destroy.sh, scripts/dev-env.sh, .env.example)
- [wave1-B1 OCC client (parallel with A, C, D)] New OCC settings in config.py (the openclaw_* settings go). utils/occ.py: async client with x-api-key, {data,meta} unwrap, OccError(status, code, message, request_id), chat_stream SSE line iterator, injectable transport. tests/fake_occ.py and its client tests. (services/oce-svc/app/config.py, services/oce-svc/app/utils/occ.py, services/oce-svc/tests/fake_occ.py, services/oce-svc/tests/test_occ_client.py)
- [wave1-C work-svc console removal (parallel with A, B1, D)] Delete console_gate and its tests. Remove the console public paths, console_url, the Entra 'console' callback and the Cedar openclaw.console action plus its tests. Rename _push_to_openclaw to _push_to_oce. GET /status passes workspace_id. Drop the legacy openclaw_agent field and run `make openapi`. Update the comment-only mentions. (services/work-svc/app/features/console_gate.py, services/work-svc/app/features/__init__.py, services/work-svc/app/middleware/token.py, services/work-svc/app/config.py, services/work-svc/app/utils/entra.py, services/work-svc/app/features/settings.py, services/work-svc/app/features/agents.py, services/work-svc/app/schemas/inbox.py, services/work-svc/app/schemas/repos.py, services/work-svc/app/models/org.py, services/work-svc/app/models/platform.py, services/work-svc/app/models/repos.py, services/work-svc/app/seed.py, services/work-svc/app/features/sync.py, services/work-svc/app/features/codex_threads.py, services/work-svc/policies/schema.cedarschema, services/work-svc/policies/artifact.cedar, services/work-svc/tests/test_console_gate.py, services/work-svc/tests/test_cedar.py, services/work-svc/tests/test_entra.py, services/work-svc/tests/test_openai_push.py, frontend/openapi/work-svc.json, frontend/src/api/gen/types.gen.ts, frontend/src/api/gen/zod.gen.ts, docs-site/openapi/work-svc.json)
- [wave1-D docs, copy and parked k8s (parallel with A, B1, C)] Rewrite the specs and oce-svc docs for OCE (oce.md replaces openclaw.md) and the docs-site pages EN+JA. Change the frontend copy in i18n and comments. Remove the OSS openclaw manifests and secrets from k8s/ and the scripts. Update the ontology comment. (specs/oce-svc.md, specs/local-dev.md, specs/auth.md, specs/agent-runs.md, specs/architecture.md, specs/deploy.md, specs/api.md, specs/rag-and-impact.md, spec.md, index.md, services/oce-svc/docs/openclaw.md, services/oce-svc/docs/oce.md, services/oce-svc/docs/codex.md, services/oce-svc/docs/api.md, services/oce-svc/docs/data.md, services/oce-svc/docs/harness.md, services/oce-svc/docs/prompts.md, services/oce-svc/docs/runs.md, docs-site/content/docs/**/*.mdx (the 46 files grep lists), frontend/src/i18n/en/org.ts, frontend/src/i18n/ja/org.ts, frontend/src/components/custom/org/OpenAIKeyCard.tsx, frontend/src/components/custom/runs/RunComposer.tsx, k8s/apps/openclaw.yaml, k8s/apps/openclaw.json5, k8s/apps/services.yaml, scripts/secrets.sh, scripts/set-openai-key.sh, services/context-svc/graph/ontology/knowledge.pg)
- [wave2-B2 OCC sync and variants (after B1; parallel with B3)] ORM and Alembic migration for occ_namespaces and occ_agents. occ_resources.py (names, variant values, fingerprints). occ_agents.py (acquire/release, busy ZSET, LRU stop, deploy queue, idle loop, status). Trim models.py (Redis generation; route() calls occ_agents.acquire for runner openclaw). Rewrite model_sync.py (sync_workspace, drop, reconcile_loop). main.py lifespan starts the reconcile and idle loops. (services/oce-svc/app/models/occ.py, services/oce-svc/app/models/__init__.py, services/oce-svc/migrations/versions/<new>_occ_resources.py, services/oce-svc/app/utils/occ_resources.py, services/oce-svc/app/utils/occ_agents.py, services/oce-svc/app/utils/models.py, services/oce-svc/app/features/model_sync.py, services/oce-svc/app/main.py, services/oce-svc/tests/test_models.py, services/oce-svc/tests/test_occ_sync.py, services/oce-svc/tests/test_occ_agents.py)
- [wave2-B3 runner and registry (after B1; parallel with B2)] runners/occ.py: execute, complete, explain, _run_tool, wire aliases, history bootstrap, replay mode. Delete runners/openclaw.py. ToolSpec.chat(). execute.py: RUNNERS, wire tool names, run.started agent_id and requested_effort, models.release in finally. registry.py: enhance via occ.complete, and system.status(workspace_id). Update comment-only mentions and seed descriptions. Tests. (services/oce-svc/app/runners/occ.py, services/oce-svc/app/runners/openclaw.py, services/oce-svc/app/features/tools.py, services/oce-svc/app/features/execute.py, services/oce-svc/app/features/registry.py, services/oce-svc/app/features/runs.py, services/oce-svc/app/features/web_tools.py, services/oce-svc/app/features/platform_tools.py, services/oce-svc/app/prompts/assemble.py, services/oce-svc/app/seeds.py, services/oce-svc/tests/test_occ_runner.py, services/oce-svc/tests/test_occ_errors.py, services/oce-svc/tests/test_openclaw_errors.py, services/oce-svc/tests/test_chat_approval.py, services/oce-svc/tests/test_platform_tools.py, services/oce-svc/tests/test_redact.py, services/oce-svc/tests/test_non_agentic.py, services/oce-svc/tests/test_registry.py, services/oce-svc/tests/test_occ_live.py)
- [wave3-verify (last, sequential)] 1) make check (black, ruff, line limits, tests, typecheck). 2) make sandbox-image, the codex --version and bwrap checks, and one Codex code run. 3) After the OKs: make oce-tools, oce-up (oce-key runs inside), oce-migrate. 4) OCE_LIVE=1 make oce-live-check; record the deploy seconds, the persistence result and any tool-name clash in the plan. 5) App E2E: chat with a tool and an approval, a plan run, an effort switch, a key rotation and a key removal. 6) NON_AGENTIC=TRUE check, then the browser check on localhost:5173 (screenshot + console). 7) make docs-check (regenerates generated.json). 8) Tick the plan, update aidlc-state.md, add one line to audit.md. (aidlc-docs/construction/plans/r88-oce.md, aidlc-docs/aidlc-state.md, aidlc-docs/audit.md, docs-site/data/generated.json)

## Needs the user's OK

- Get k3d, helm and kubectl without a global install, into the git-ignored .tools/bin (my recommendation). Each is checked against its published sha256: k3d v5.8.3 from https://github.com/k3d-io/k3d/releases/download/v5.8.3/k3d-darwin-arm64 (about 25 MB); helm v3.19.2 from https://get.helm.sh/helm-v3.19.2-darwin-arm64.tar.gz (about 17 MB); kubectl v1.35.0 from https://dl.k8s.io/release/v1.35.0/bin/darwin/arm64/kubectl (about 55 MB). The global alternative is `brew install k3d helm kubernetes-cli`, which installs whatever versions brew has, not the pins, and replaces the global kubectl 1.29.2. Node 24 is not needed: the default occ path never runs host node.
- Clone https://github.com/openclaw/openclaw-enterprise into .data/oce/src at commit 96bbb2537e33e623423a412915b837543786dcf5 (`git clone --filter=blob:none`; size unknown, probably tens of MB). Then download the Go modules from proxy.golang.org (cobra, compose-go, yaml, x/sys and their indirect deps; probably tens of MB) into .data/oce/go to build bin/occ.
- Run the first `occ dev up` from that checkout. It pulls rancher/k3s v1.36.4, postgres 18.6, node 24.22.1-bookworm and the Envoy Gateway v1.6.7 manifest and images. It builds the controller and runtime images from source, including pnpm deps inside Docker: several GB of downloads. OCE asks for about 20 GB free inside the Docker VM, and the first build takes minutes.
- Docker Desktop: raise memory from 7.65 GiB to 12 GiB (Settings → Resources) so two Agent slots fit; at 7.65 GiB, OCE_MAX_RUNNING_AGENTS must stay 1. Make sure about 20 GB of the VM disk is free; Docker uses about 17 GB now. Optional: `docker builder prune` would reclaim about 2.2 GB of build cache.
- Sandbox rebuild: downloads @openai/codex@0.177.4 for linux from registry.npmjs.org (about 420 MB unpacked) plus the nodejs/npm debs for the build stage.
- Edit AGENTS.md. Change the hard rule 'Dev runs locally, not on Kubernetes' to add 'except OpenClaw Enterprise, which runs on a local k3d cluster (R88)', and add the oce-* commands. Update specs/local-dev.md to match.
- Retire the R42 workspace-admin OpenClaw console: the work-svc gate, the Cedar openclaw.console action, the console host on the ingress and CONSOLE_URL. The OCC Console becomes operator-only, with OCC's own password login. A workspace-admin OCE console waits for production OIDC/SCIM. Also mark R53 (OpenClaw codex plugin, sandbox, scheduler) as replaced. Following the requirements-first rule, these go into requirements.md before any code.
- Workspace OpenAI keys get a second copy inside OCE: a Credential Source in OCC's PostgreSQL, a per-revision Kubernetes Secret, and the env of the Embedded Gateway. In Embedded mode, tools could read the key, and every deploy needs development:true.
- oce-svc's .env gets OCC_API_KEY, which is the OCC Installation-admin bootstrap key and expires after 30 days. Renewing it means issuing a key in the OCC Console.
- Each deploy runs a startup model probe on the workspace key, and the live check makes a few chat calls. Small OpenAI charges.
- Only if they are needed: OCC_DEVELOPMENT_CODEX_VERIFICATION_MODE=danger-full-access, which skips the Codex sandbox probe if it fails on the linuxkit kernel and would otherwise roll back the whole cluster; and OCE_K3D_DNS_RESOLVER=k3d, if image pulls stall on Docker Desktop DNS (OCE PR #1557).
- Optional, done by you: trust .data/oce/state/browser-ca.crt in the login keychain so the browser accepts https://console.occ-dev-doublea.oce.localhost:8443. Otherwise use curl --cacert.
- Leftovers I will not delete. Delete them yourself if you want: .data/openclaw/runtime/ (its keys.json holds the workspace OpenAI keys in plaintext, so delete it), Docker volume doublea_openclaw, network doublea_openclaw_edge, image ghcr.io/openclaw/openclaw:2026.12.13. `make oce-destroy` (permanent; it deletes only the occ-dev-doublea k3d cluster and its state) also needs your explicit OK each time.

## Risks and losses

- LOSE: model and effort per request for chat, plan and enhance runs. They become per Agent variant. Switching effort waits for a deploy of unknown length (the ceiling is 15 min), or falls back to the running default when slots are full: on 7.65 GiB there is only one slot. Codex code runs keep per-run model, effort and key.
- LOSE: hot reload. Every key, model or effort change creates a new revision and restarts the pod (1 replica, Recreate, no rollback). We hold deploys until no run is in flight, at most 120 s. After that, the open chat request gets 502/503 or a stream without [DONE], and the run fails with 'send it again'. The native turn may still finish in the session, unseen by us.
- LOSE: /v1/responses semantics. previous_response_id and structured function_call_output are gone: tool results reach the model as flattened text. max_output_tokens, per-request reasoning and parallel_tool_calls are silently dropped. Each model turn is capped at 600 s, even though harness timeout_s allows up to 7200.
- LOSE: conversation memory across a model or effort switch or a redeploy, because Gateway sessions are per Agent and do not carry across revisions. This is only partly restored by re-sending up to 20 earlier turns as text, which may duplicate history once when state does survive.
- LOSE: the workspace-admin console (R42) and OpenClaw's /healthz and /v1/models in system.status.
- UNVERIFIED, to settle in the live check: whether the stopped assistant tool_call is saved in the session (we re-send it anyway; OCE_CHAT_HISTORY=replay is the fallback); whether tools.exec.security 'deny' is accepted; tool-name clashes beyond web_search; whether history survives a redeploy; Agent name rules; deploy and outage times; the Kubernetes log label in oce-logs.
- PRE-1.0: OCE has no releases or tags, so we pin an unreleased main commit (96bbb25) built from source. The API may change. Published images (stable = 338537b) cannot be used until their revision label matches our pin. Some OCE docs contradict the code (stale console SSO text, standalone mode).
- MACOS: the OCE k3d profile is never tested on macOS + Docker Desktop in OCE CI. An open PR reports DNS stalls and a node exit 137 (OOM) on a Mac. The Codex 0.164.0 sandbox probe on the linuxkit kernel can roll back the whole startup. kubectl skew is handled by the repo-local 1.35.0.
- MEMORY: each Embedded Agent requests 2560Mi. Together with the Compose stack (Neo4j about 1 GB) and a Codex sandbox (up to 4 GiB), the 7.65 GiB VM can OOM.
- EMBEDDED IS DEV-ONLY: it needs development:true on every deploy, and tools could read OCE_MODEL_API_KEY (we deny exec and runtime tools). Production must move to Dedicated OpenClaw + OpenShell on amd64 Linux. There the provider id must be 'openai', compat.* is dropped (reasoningEffortMap is lost), rows need contextWindow, maxTokens and cost, and a custom base URL needs a Static Connection Template. That needs a second Configuration builder.
- SECRETS: workspace keys gain copies in OCC PostgreSQL, Kubernetes Secrets and Gateway env. The OCC key in oce-svc is Installation admin. The bootstrap key expires in 30 days. The dev TLS certs expire in 3 months with no renewal, which forces `oce-destroy` + `oce-up`. Reconcile then rebuilds Namespaces and Agents from DoubleA's settings, but chat transcripts are lost.
- PRIVACY: OCC chat transcripts appear in the Agent UI session list for anyone with operate on that Agent. The user label is not an access boundary. Sessions pile up per conversation, and there is no delete API.
- NETWORK: Agents only reach public IPv4 TCP/443. A workspace base URL on a private IP, on plain http, or on localhost will fail.
- Port 3000 is a common dev-server port. k3d fixes the ports when the cluster is created, so changing them later needs oce-destroy.
- Enhance-prompt (agents.enhance_prompt) can hit work-svc's RPC timeout while the default variant is still deploying.
- Stop or pause aborts only our HTTP request. The native turn keeps running and spends tokens until it ends. Our tools are client-side, so no tool side effect runs.
