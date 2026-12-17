# OpenClaw Enterprise (OCE): evaluation, 2026-12-17

User ask: move the oce-svc OpenClaw images to OpenClaw Enterprise (wider sandboxes). Status: **decided 2026-12-17:
the user chose OCE over every option below ("Just Remove current OpenClaw! OpenClaw Enterprise is the point."), R88.** Research: workflow wf_316331b6-e91 (3 topics, each claim checked against its
source: 107 of 109 checks agreed, 2 corrected, 1 unsupported).

## Verdict

No. OpenClaw Enterprise (OCE) is not a newer gateway image. It is a control plane (OCC) with its own PostgreSQL and its own login system, and it deploys one gateway per Agent onto Kubernetes. Its only Compose mode, Docker Compute, cannot deploy Agents (https://docs-enterprise.openclaw.org/reference/drivers/docker-compute/). The API we use also changes: - OCC chat does not expose /v1/responses, and it rejects x-openclaw-* headers. - `$include` and hot reload are gone. - OpenShell sandboxing needs Kubernetes plus dedicated execution and uses stock AMD64 images. None of this is documented for this Apple Silicon Mac (https://docs-enterprise.openclaw.org/reference/agent-http-chat/, https://docs-enterprise.openclaw.org/guides/topics/sandbox/). Swapping compose.yaml:81 to ghcr.io/openclaw/openclaw-enterprise-runtime would only give us a patched gateway built from an unreleased commit, with older Codex 0.164.0 and no control plane or sandbox (https://github.com/openclaw/openclaw-enterprise/blob/main/deploy/runtime/README.md).

## Conflicts with project rules

- AGENTS.md says 'Dev runs locally, not on Kubernetes ... k8s/ is parked'. OCE deploys Agents only through Kubernetes Compute, so local dev means k3d via `occ dev up`. Even the hybrid profile (OCC_DEVELOPMENT_CONTROL_PLANE=compose) runs Agents in k3d (https://docs-enterprise.openclaw.org/guides/deploy/local-kubernetes-development/). The user must explicitly change this rule.
- Global installs need the user's OK. Checked on this Mac: k3d and helm are missing. kubectl is 1.29.2 but OCE pins 1.35.0. node is 22.12.0 but OCE needs >=24.22.1. The OpenShell path also needs pnpm 11.15.1 and yq 4.48.1. Go 1.27.4 is already fine (https://docs-enterprise.openclaw.org/guides/deploy/local-kubernetes-tools/).
- Docker Desktop needs a settings change. The VM has about 7.6 GiB RAM and 10 CPUs. The Quickstart needs about 20 GB of storage inside the VM, and the local k8s guide uses a 16 GiB machine (https://docs-enterprise.openclaw.org/guides/quickstart/). Raising these is the user's call.
- R40 says 'official image pinned to the latest stable release tag (never latest)'. OCE has no GitHub releases and no git tags. Its images only have sha-<commit> tags and the moving stable/latest channels, pinned by digest (https://docs-enterprise.openclaw.org/guides/deploy/published-images/). R40 would have to be rewritten.
- R53 (use OpenClaw's codex plugin, sandboxing and scheduler) and R42 (trusted-proxy behind our nginx) clash with OCE. OCE owns gateway auth (x-occ-identity), forces agents.defaults.sandbox.mode off, and turns cron triggers off on dedicated gateways (https://docs-enterprise.openclaw.org/reference/configuration/). Per the requirements-first rule, a new requirement goes into aidlc-docs/inception/requirements.md first.
- OCE is pre-1.0 and meant for internal pilot workloads (https://openclaw.ai/enterprise). The Kubernetes setup is labeled 'for development and evaluation', and OpenShell production qualification is incomplete (https://docs-enterprise.openclaw.org/guides/deploy/kubernetes-setup/).
- No license or account conflict: OCE is MIT and free, with no key or paid tier (https://openclaw.ai/enterprise). But it adds a second identity system (email/password, Google/OIDC, SCIM) and a PostgreSQL 18.6 next to work-svc/Entra (https://docs-enterprise.openclaw.org/reference/authentication/). NON_AGENTIC=TRUE would also have to hide the OCC Console (/console/) and the per-Agent agent-<hash> hosts.
- 'Work only inside this folder' and 'never delete Docker volumes' both apply. The OCE checkout, the occ build and the k3d cluster with its volumes live outside our Compose stack. The checkout would need a git-ignored path inside the repo, and `occ dev down` must not touch the doublea_* volumes.
- The rule that specs and code change together applies: specs/oce-svc.md, specs/local-dev.md, specs/auth.md, specs/agent-runs.md, specs/architecture.md and services/oce-svc/docs/openclaw.md all describe the open-source gateway and would change in the same PR.

## Gaps (what we use → in OCE → work)

| We use | In OCE | Work |
|---|---|---|
| services/oce-svc/app/runners/openclaw.py:103,244: streamed POST /v1/responses with client function tools, tool_choice, function_call_output and previous_response_id (execute() and complete()) | DROPPED. OCC exposes only POST /agents/:agentId/chat. It is Chat Completions style: a messages array, stream:true for SSE ending in [DONE], 20 MiB bodies, a 10-minute deadline, no bytes while tools run, and no automatic retry. Responses routes are not exposed. Whether client function tools pass through is not documented. | Rewrite execute() and complete() for chat completions. Replace previous_response_id with resending the full history or the `user` label. Redesign the client-side tool loop (platform tools, approvals), which may have to move server-side as OCE plugins. Large. |
| openclaw.py:84-90 headers: Bearer OPENCLAW_GATEWAY_TOKEN, x-openclaw-session-key, x-openclaw-model=dw-<ws>-<effort>/<model> | CHANGED. Caller-supplied x-openclaw-* headers are rejected, and model must be omitted or 'openclaw'. Continuity uses the `user` label (1-128 bytes; it is not an access boundary). Auth is an x-api-key OCC service API key with exact-Agent operate. | Per-request model choice is gone, so the route has to become per-Agent config (one Agent per workspace×route). Map the session key ws:<ws>:agent:<key>:<conv> onto the user label. |
| openclaw.py:31-57,214: matches OpenClaw error text (provider-pause message, 'previous_response_id' 400 resend) | CHANGED or unknown. OCC proxy errors sit in the path, SSE errors can arrive after HTTP 200, and previous_response_id is gone. | New error classifier, and rewrite tests/test_openclaw_errors.py. |
| features/registry.py:236-247 system.status: GET /healthz and GET /v1/models | DROPPED through OCC. The model-list route is not exposed, and the Console has no live health view. | Read status from the OCC Agent API or k8s, and build the model list from our own config. |
| config.py:31-34,41-52: openclaw_url, openclaw_gateway_token, openclaw_agent, openclaw_runtime_dir | CHANGED. The URL becomes the OCC API (:3000 locally), the token becomes an IAM ServicePrincipal API key, the agent becomes an agentId inside a Namespace, and the runtime dir is no longer needed. | New settings and new .env keys. The OCC key must never reach Agent pods. |
| utils/models.py model router: $include providers.json5, file SecretRef keys.json, params.thinking, modelPolicy, compat.supportedReasoningEfforts, file-watcher hot reload | CHANGED or DROPPED: - `$include` is forbidden and literal keys are rejected. - The model key comes from one harnessAuth Credential Source per Agent; an embedded custom provider reads OCE_MODEL_API_KEY. - A file SecretRef for model keys effectively does not work. - One provider per Agent. - modelPolicy.allow is kept. - params.thinking is undocumented. - compat.supportedReasoningEfforts is documented only for dedicated Codex. - Saving a Configuration does not touch running Agents; you must deploy a new AgentRevision. | Replace the file writer with an OCC API client: POST /namespaces, POST /namespaces/:ns/credential-sources, PATCH the whole Configuration (≤1 MiB), then deploy. Redesign the per-effort dw-<ws>-<effort> providers. Large. |
| features/model_sync.py reconcile_loop and work-svc settings.py:111-123 _push_to_openclaw | CHANGED. Every key or policy change means a redeploy. Each gateway Deployment has 1 replica and uses Recreate, so each change causes a short outage. | Reconcile against OCC resources, debounce redeploys, and drop the 'hot reload' assumption from the tests. |
| infra/local/compose.yaml:78-97 openclaw service, plus Makefile agentic-up/down, openclaw-logs, openclaw-ui | DROPPED. There is no standalone gateway container. Agents run only on Kubernetes Compute (k3d locally), and Docker Compute cannot deploy Agents. | Replace with `occ dev up` (k3d, Kubernetes-only profile) or the hybrid Compose control plane plus k3d, and rewrite the Makefile targets. |
| compose.yaml:57-75 and the ingress default.conf.template: trusted-proxy via x-doublea-user, fixed IP 172.30.18.2, bearer map, scope capping, API listener :18789 | CHANGED. OCE renders trusted-proxy with userHeader x-occ-identity and requires x-openclaw-scopes. A patched Envoy Gateway terminates TLS, and token auth is rejected. A human ingress may sit in front only if it overwrites x-occ-identity and x-openclaw-scopes and strips x-occ-browser-key on every HTTP and WebSocket request. | Rewrite the nginx console host to that contract, or use the OCC per-Agent host. The machine API listener is replaced by OCC. |
| infra/local/openclaw/openclaw.json5 (gateway, auth, secrets, agents, tool deny list) | Format KEPT, behaviour CHANGED. It is stored unchanged as Configuration values, but OCE owns gateway.auth and TLS and forces sandbox.mode off. At deploy it sets tools.exec.mode to full if unset. Managed mode makes the config read-only and turns terminals off. Dedicated gateways turn cron triggers off. | Port it without $include or secrets, keep the tool deny list, and set exec security explicitly. |
| infra/local/sandbox/Dockerfile:4-11: codex and bwrap copied from the OpenClaw image's pnpm vendor path (Codex 0.177.4) | CHANGED and likely to break. The OCE runtime image is built from an unreleased commit with stock Codex 0.164.0, and its internal layout is unverified. | Install Codex from its own pinned @openai/codex package so CODEX_VERSION no longer depends on the gateway image. Needed in every option. |
| runners/codex.py and appserver.py: one docker container per run, `codex app-server` over stdio, seccomp.json and bwrap (R54) | NOT REPLACED: - The OCE sandboxes (OpenShell 0.1.11 or Strands Box) wrap a whole dedicated Harness per AgentRevision, shared by all its sessions. - They work only on k8s with dedicated execution, and per-tool sandboxes are deferred. - Landlock is a hard requirement, and the OpenShell images are stock AMD64. | Keep our sandbox. For stronger per-run isolation, later evaluate standalone OpenShell, whose support matrix lists macOS Apple Silicon via Docker Desktop. |
| work-svc console_gate.py, Cedar openclaw.console, CONSOLE_URL=openclaw.doublea.localhost:8080 | CHANGED. The native Control UI is off by default. It is reachable only at https://agent-<hash>.<domain>/ through OCC, with a human OCC session holding operate or administer. Google sign-in does not get native browser access. The OCC Console is at /console/. | Either map Entra to OCC OIDC and Groups, or keep auth_request in an operator-managed human ingress. NON_AGENTIC must hide it. |
| .env.example:50-67 and scripts/dev-env.sh: OPENCLAW_VERSION, OPENCLAW_GATEWAY_TOKEN, CODEX_VERSION and SANDBOX_IMAGE kept in step by hand | CHANGED. The pin becomes a commit sha plus two digests, and the controller and runtime images must carry the same revision label. The token becomes an OCC service API key. | New env keys and an image verification step. |
| Known gap in services/oce-svc/docs/openclaw.md:140-141: one shared gateway and one allowed-model list for all workspaces | IMPROVES. Each Namespace is an isolated k8s namespace with its own Credential Sources, and each Agent gets its own gateway. This is the main real gain. | Map each workspace to a Namespace. We could copy the idea in Compose (per-workspace gateway or policy) without OCE. |

## Options

- **A: Stay on OpenClaw OSS 2026.12.13 in Compose and adopt specific OCE ideas**: Keep the current gateway. Make the changes every path needs: - Build the sandbox from a pinned @openai/codex instead of copying it out of the gateway image. - Put an agent-backend interface in oce-svc. - Borrow OCE ideas: isolation per workspace (a gateway or allowed-model list per workspace), and egress deny-by-default plus a credential-placeholder proxy for code runs. Effort: S–M: about 2–4 days. Risks: We get no OCE governance or audit, and R53 is still only partly met. We keep tracking OpenClaw OSS releases ourselves.
- **B: Run OCE on a local k3d cluster for agentic only (rest stays in Compose)**: Run `occ dev up` (Kubernetes-only profile, no OpenShell). Rewrite the oce-svc runner to OCC /agents/:id/chat, the model router to the OCC API (Namespaces, Credential Sources, Configurations, deploys), and the nginx/console auth to the x-occ-identity contract. Effort: L: about 3–5 weeks of code, specs and tests, plus infra setup. Risks: - Breaks the 'no Kubernetes in dev' rule. - Needs brew installs (k3d, helm), kubectl 1.35, Node 24.22.1, and Docker Desktop at about 16 GB RAM plus 20 GB disk. - Moving sha-only images. - Loses the /v1/responses client-tool loop, per-request model choice and hot reload. - The sandbox the user wants (OpenShell) is not documented on Apple Silicon, so B on this Mac adds no new sandbox unless we add a Linux amd64 VM.
- **C: Move to OCE when k8s/ is unparked and OCE ships 1.0**: Target OCE on a real cluster: K8s 1.35+, Envoy Gateway 1.8.5+/1.9.2+, cert-manager, Agent Sandbox 0.5.2, OpenShell 0.1.11, Postgres 18.6 with TLS, amd64 agent nodes with Landlock. Do the A prep now so an OCE adapter drops in behind the backend interface. Effort: Prep is S now (shared with A). The migration is L later, about 4–8 weeks. Risks: The benefit is delayed. The OCE API may change before 1.0, and the 1.0 date is unknown.
- **D: Literal image swap (compose.yaml:81 to openclaw-enterprise-runtime)**: Point the gateway at ghcr.io/openclaw/openclaw-enterprise-runtime@sha256:… and run it as a plain gateway. Effort: XS: about 1 hour. Risks: Gives no control plane and no sandbox. Codex drops from 0.177.4 to 0.164.0, the gateway is an unreleased commit, R40 breaks (sha tags only), the sandbox Dockerfile's pnpm path probably breaks, and it is unsupported outside OCC. Not recommended.

## Recommended

A now, with C as the planned target. Run B only as a time-boxed throwaway spike if the user approves the installs and Kubernetes. Why: - The stated goal ('wider sandboxes') is not available through OCE on this Apple Silicon Docker Desktop. OpenShell needs Kubernetes plus dedicated execution and stock AMD64 images. - Our code runs already use our own per-run sandbox, which OCE does not replace. - A full move would rewrite the runner, the model router and auth for pre-1.0 software with no tagged releases. - A also does the prep (decoupling Codex, a backend interface) that makes C cheap later.

First steps:

- Get the user's choice (A+C, or a B spike) before any edits. Then add a requirement to aidlc-docs/inception/requirements.md, e.g. 'R-next: OCE evaluated 2026-12-17; dev stays on OpenClaw OSS 2026.12.13 in Compose; move to OCE when k8s/ is unparked and OCE reaches 1.0', and note the impact on R40 and R53.
- Decouple Codex from the gateway image. In infra/local/sandbox/Dockerfile, replace the `FROM ${OPENCLAW_IMAGE}` stage with a node build stage that installs the pinned @openai/codex@${CODEX_VERSION} and copies the same vendor/*/bin/codex and codex-resources/bwrap. Keep the `codex --version` and `test -x bwrap` checks. Remove the OPENCLAW_IMAGE build arg (compose.yaml:99-107). Then run `make sandbox-image` and one code run.
- Fix the Codex path mismatch in services/oce-svc/docs/openclaw.md:10 and services/oce-svc/docs/codex.md:9,14 in the same change.
- Add an agent-backend interface in oce-svc with execute, complete, status and sync_models. Make runners/openclaw.py its only implementation, and route features/registry.py (status, prompt enhancer) and features/model_sync.py through it, so an OCE adapter can be added later without touching execute.py.
- Add a short 'OpenClaw Enterprise: why not yet' section with the gap table to specs/oce-svc.md and services/oce-svc/docs/openclaw.md. Tick the active plan, update aidlc-docs/aidlc-state.md, and add one line to aidlc-docs/audit.md. Run `make check`.
- Only if the user approves a B spike, ask first for each of these: - `brew install k3d helm` - kubectl 1.35 - `nvm install 24.22.1` - Docker Desktop at 16 GB RAM Then: 1. Clone github.com/openclaw/openclaw-enterprise into a git-ignored `.data/spikes/oce`. 2. Run `go build -trimpath -o bin/occ ./cmd/occ && ./bin/occ dev up`. Ports 3000, 8443 and 6443 are free here. 3. Create a Namespace, an OpenAI Credential Source and one Agent. 4. Curl POST $OCC_URL/agents/$ID/chat with x-api-key and a `tools` array to test function-tool passthrough. 5. Tear down with `./bin/occ dev down` and check that the doublea_* volumes are untouched.

## Open questions

- What does the user mean by 'sandboxes'? The code-run sandbox (R54, already our own Docker+bwrap) or chat-agent isolation? OCE's sandbox wraps a whole Agent revision, not a single run.
- Does OCC /agents/:id/chat pass through client function tools, tool_choice and tool results? Our platform-tool and approval loop depends on it, and the docs do not say.
- Is gateway.http.endpoints.responses honored in a Configuration, and can /v1/responses be reached through an operator-managed human ingress?
- Does per-model params.thinking pass through, and does compat.supportedReasoningEfforts work outside dedicated Codex?
- One provider per Agent: does each dw-<ws>-<effort> variant count as a separate provider, which would mean many Agents per workspace?
- How long does a redeploy take, and how long is the outage, when a key or policy changes (1 replica, Recreate)?
- Does OCE with OpenShell work on Apple Silicon Docker Desktop (linuxkit kernel 6.12 here, stock AMD64 OpenShell images)? The docs cover only Linux hosts.
- How much CPU and RAM does local k3d need? Only about 20 GB of disk is documented, and Docker Desktop here has about 7.6 GiB RAM.
- Can OCC accept our Entra login through OIDC and still allow native Agent UI access? Google sign-in cannot.
- When will OCE ship 1.0 and tagged releases, and will its pinned Codex (0.164.0) track newer versions such as our 0.177.4?
- Does OCC's bundled PostgreSQL 18.6 in k3d have to coexist with our pgvector pg18, or can it share it? Production wants an external Postgres 18.6 with TLS.

## Sources

- https://openclaw.ai/blog/openclaw-enterprise
- https://openclaw.ai/enterprise
- https://github.com/openclaw/openclaw-enterprise
- https://github.com/openclaw/openclaw-enterprise/blob/main/deploy/runtime/README.md
- https://docs-enterprise.openclaw.org/guides/concepts/
- https://docs-enterprise.openclaw.org/guides/quickstart/
- https://docs-enterprise.openclaw.org/guides/deploy/published-images/
- https://docs-enterprise.openclaw.org/guides/deploy/kubernetes-setup/
- https://docs-enterprise.openclaw.org/guides/deploy/local-kubernetes-development/
- https://docs-enterprise.openclaw.org/guides/deploy/local-kubernetes-tools/
- https://docs-enterprise.openclaw.org/reference/cli/local-development/
- https://docs-enterprise.openclaw.org/reference/drivers/docker-compute/
- https://docs-enterprise.openclaw.org/reference/drivers/kubernetes-compute/
- https://docs-enterprise.openclaw.org/reference/drivers/kubernetes-compute/gateway-authentication/
- https://docs-enterprise.openclaw.org/reference/agent-http-chat/
- https://docs-enterprise.openclaw.org/reference/agent-native-admin/
- https://docs-enterprise.openclaw.org/reference/authentication/
- https://docs-enterprise.openclaw.org/reference/configuration/
- https://docs-enterprise.openclaw.org/reference/configuration/secrets/
- https://docs-enterprise.openclaw.org/reference/agents/gateway-managed-mode/
- https://docs-enterprise.openclaw.org/reference/harness-execution/
- https://docs-enterprise.openclaw.org/reference/namespaces/
- https://docs-enterprise.openclaw.org/reference/console/
- https://docs-enterprise.openclaw.org/guides/topics/sandbox/
- https://docs-enterprise.openclaw.org/reference/drivers/sandbox/
- https://docs-enterprise.openclaw.org/reference/drivers/openshell-sandbox/
- https://docs.nvidia.com/openshell/latest/about/support-matrix
- Local checks: infra/local/compose.yaml:78-107, aidlc-docs/inception/requirements.md:121,152; host tools (k3d/helm missing, kubectl 1.29.2, node 22.12.0, go 1.27.4, arm64, Docker Desktop ~7.6 GiB RAM)
