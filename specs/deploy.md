# Deploy

**Built (R91):** oce-svc with OpenClaw Enterprise on any Kubernetes, completely configured by one command:
`make oce-k8s CMD=up`. Manifests: `services/oce-svc/manifests/`, installer: `scripts/oce_k8s/`, guide:
[OCE-API.md](../services/oce-svc/docs/OCE-API.md#deploy). It takes OCE's published images (of the
commit that was tested, `TESTED` in `scripts/oce_k8s/release.py`, pinned by digest), not the commit of the local
development cluster. `make oce-one CMD=up` does it on one computer, with a k3d cluster of its own (R92). Checked on
2026-12-22 on a new k3d cluster.

| Namespace | Holds |
|---|---|
| `oce-system` | OpenClaw Enterprise |
| `oce-svc` | oce-svc, `oce-tenants`, one Pod per Codex run |
| `oce-data` | Postgres and Redis, unless `OCE_DATA=external` |
| `oce-<15 hex>` | OCE's agents, one namespace per control namespace |

**Later (Operations phase)**, for the rest of DoubleA. Create these only when we reach it:

```
services/<svc>/manifests/     each service owns its k8s yaml (Deployment, Service, HPA)
frontend/manifests/           same for the frontend
k8s/local/                    Docker Desktop: ConfigMaps (doublea-flags), nginx ingress, infra pods
k8s/azure/                    AKS: ConfigMaps, F5 ingress (BIG-IP / NGINX Plus), secrets refs
infra/local/                  Docker Compose for dev (exists now: compose.yaml)
infra/azure/                  Terraform: VNet + subnets, AKS, Postgres Flexible Server (+pgvector),
                              Redis, storage (MinIO → Blob), WAF (Front Door / App Gateway) + rule exclusions
```

- Flow: browser → F5 ingress (nginx locally) → frontend → `/api` → work-svc. `/rpc` never exposed.
- Host names (R41): local `infra/local/ingress/templates/default.conf.template` is the reference; F5 does the same
  on the real domain over https:
  | Local (`:8080`) | Cloud (F5, TLS) | Rule |
  |---|---|---|
  | `doublea.localhost` | `doublea.<domain>` | `/` → frontend, `/api` → work-svc (SSE: no buffering; WebSocket); `/rpc` → 404 |
  | `localhost` (Entra callbacks) | not needed: Entra takes https on the real domain, so `ENTRA_REDIRECT_BASE` = the app URL | `/api/v1/auth/entra/*` → work-svc |
- No agent console host and no OpenClaw API listener: OpenClaw was removed in R88 step 1. OpenClaw Enterprise runs
  beside the app; per environment: [below](#openclaw-enterprise-by-environment-r88).
- `NON_AGENTIC` lives in the `doublea-flags` ConfigMap, shared by work-svc and oce-svc.
- WAF exclusions: note rich-text fields (issue description, comments) and JWT headers may need rule
  exclusions; decide when the WAF is built. Not mandatory now.
- The old phase-1 manifests in `k8s/` (flat) get split into this layout at that time.

## OpenClaw Enterprise by environment (R88)

Which configuration OpenClaw Enterprise (OCE) and DoubleA need on each target. The full note with per-environment
checklists is `docs-site/content/docs/config/oce.mdx`. OCE is pinned to an unreleased commit `96bbb2537e33` (pre-1.0, so
its API may change; `aidlc-docs/construction/plans/r88-step3-design.md:461`). `OCE/` = the checkout `.data/oce/src/`.

**Status on 2026-12-17.** Local k3d (row 1) works: cluster `occ-dev-doublea` runs, `make oce-key` saved `OCC_URL` and
`OCC_API_KEY` in `.env`, and `make oce-check` passes (`r88-openclaw-enterprise.md:55-70`). oce-svc does not read them yet
(`services/oce-svc/app/config.py:14-51`); step 3 adds them (`r88-step3-design.md:294-311`). The Kubernetes and cloud rows we
target (any Kubernetes, Argo CD, AKS) are planned; nothing runs there.

| # | Target | For DoubleA | Install | Sign-in (operators only) |
|---|---|---|---|---|
| 1 | Local Mac: Compose infra + OCE on k3d (Kubernetes-only, sandbox `none`) | **yes**, working today; OCE's default profile (`OCE/docs/reference/cli/local-development.md:7,117-119`) | `make oce-tools oce-src agentic-on oce-up`, then `make oce-check` (`Makefile`, OCE targets) | `admin@development.openclaw.invalid` + `.data/oce/state/initial-admin-password` (`Makefile` `oce-console`) |
| 2 | OCE hybrid: Compose OCC + k3d Agents | no: `oce-up.sh` never sets `OCC_DEVELOPMENT_CONTROL_PLANE` (`scripts/oce-up.sh`) | `OCE/docs/guides/deploy/local-kubernetes-development.md:120-131` | `admin@openclaw.local` + `OPENCLAW_DEV_PASSWORD` (`OCE/compose.yaml:5,79`) |
| 3 | OCE Docker Compute (OCE preview) | no: it cannot deploy Agents (`OCE/docs/reference/drivers/docker-compute.md:24-31`) | — | same as 2 |
| 4 | Podman engine | no: the scripts hardcode Docker (`scripts/oce-up.sh`, `Makefile:4`) | OCE: rootful Podman only (`OCE/docs/guides/deploy/local-kubernetes-podman.md:24-64`) | same as 1 |
| 5 | OCE SSH Compute | no: it has no model Credential Sources (`OCE/docs/reference/drivers/ssh-compute.md:19-29`) | — | — |
| 6 | Linux AMD64 + OpenShell | later: not on Apple Silicon (`services/oce-svc/docs/oce.md:35`) | `OCE/docs/guides/deploy/local-setup.md:81-115` | password + CA; Keycloak not supported |
| 7 | Any Kubernetes: Helm | **yes** (R91), for oce-svc without the rest of DoubleA | `make oce-k8s CMD=up` ([guide](../services/oce-svc/docs/OCE-API.md#deploy)) | password, then OIDC |
| 8 | Argo CD | planned; direct Argo ownership is experimental (`OCE/docs/guides/deploy/argocd.md:3-15`) | Argo for dependencies, `occ` for OCC | same as 7 |
| 9 | AKS | our cloud target; for OCE it is a preview, not verified live (`OCE/docs/guides/deploy/kubernetes.md:16-20`) | row 7 on AKS | Entra as OIDC, v2 issuer (`OCE/docs/guides/deploy/oidc-sign-in.md:58`) |
| 10 | EKS / GKE / OpenShift | not our targets; EKS has OCE's only cloud recipe, for evaluation (`eks-openshell-setup.md:11-12`) | OCE guides | OIDC or Google |

Local Mac (row 1), from the first run (three tries, `r88-openclaw-enterprise.md:59-65`):
- Docker Desktop: 12 GiB memory, ~20 GB free disk. At 7.65 GiB the runtime image build ran out of Node heap (3110 of
  4352 MB) and occ rolled back. The first run takes ~15-20 min with a warm build cache.
- DNS: the k3d node gets Docker Desktop's VM resolver 192.168.65.254, which the k3d network cannot reach, so every pull stalls
  (`k3d` gives the same; occ refuses loopback). For a new cluster, `oce-up.sh` defaults `OCE_K3D_DNS_RESOLVER=1.1.1.1` on macOS;
  that default has not run yet. The current cluster was made without a resolver setting and fixed live (node `resolv.conf` set
  to 1.1.1.1/8.8.8.8, CoreDNS restarted). On a restart (`make oce-up` with existing state), `oce-up.sh` runs
  `nslookup registry-1.docker.io` in `k3d-<cluster>-server-0`; if that fails and the resolver is an IPv4 address, it rewrites
  the node `resolv.conf` and restarts CoreDNS (`scripts/oce-up.sh`).
- A Docker Desktop restart stops the Compose infra (no restart policy): run `make infra-up`; the data is kept.
- A failed or Ctrl-C'd first run: occ rolls back, and a clean rollback removes the cluster and `.data/oce/state`. occ keeps the
  state when its rollback cleanup fails ("rollback incomplete; preserving …", e.g. a namespace deletion hanging while DNS is
  broken; 2-minute cleanup timeout), when `OCC_DEVELOPMENT_KEEP_ON_FAILURE` is set, or after a hard kill. `make oce-up` detects
  leftover state (no cluster or no service key) and says to run `make oce-destroy CONFIRM=1`, then `make oce-up`; it also
  refuses while another `occ dev up` runs (`scripts/oce-up.sh`).
- Configuration is okay when `make oce-check` passes: Console 200 with the local CA, admin password sign-in, and
  `GET /installation` 200 with `OCC_API_KEY`. It prints no secret (`scripts/oce-check.sh`).

Rules for every target:
- `NON_AGENTIC=TRUE` means no OCE. Locally, `oce-up.sh` refuses to start (`scripts/oce-up.sh`) and `agentic-off` pauses the cluster
  through `make oce-down` (`Makefile` `agentic-off`; `scripts/oce-down.sh`). On a cluster, do not install OCE, or uninstall it. A worker at 0 replicas still leaves the API and Console up
  (`OCE/deploy/helm/openclaw-enterprise/templates/deployments.yaml:22-23`).
- Keys stay in DoubleA. The workspace OpenAI key and the GitHub App are set in Organization settings. Nobody types them into OCE.
  Step 3 pushes the OpenAI key as a Credential Source into Namespace `dw-<workspace>` (`r88-step3-design.md:161-165`).
  OCE gets no repository input (`scripts/oce-up.sh`), so OCE Agents hold no GitHub credentials.
- `OCC_API_KEY`: the bootstrap key expires 30 days after registration (`OCE/docs/reference/authentication/service-api-keys.md:160-161`).
  The Console cannot issue service keys (`OCE/docs/reference/console.md:32-33`). Renew with
  `OCC_URL=http://127.0.0.1:3000 OCC_SERVICE_KEY_FILE=<current key file> .data/oce/src/bin/occ service-key create --service-principal ID --name NAME --expires-in-days N --out FILE`
  (N is 1 to 365, default 30), then `OCC_KEY_FILE=FILE make oce-key`. Without `OCC_KEY_FILE`, `oce-key.sh` keeps a working
  `OCC_API_KEY` already in `.env`, so `make oce-up` never puts the bootstrap key back over a renewed one (`scripts/oce-key.sh`).
  The API route `POST /api/auth/service-keys` takes `expiresIn` in seconds, at most 31,536,000 (`OCE/docs/reference/authentication/service-api-keys.md:229-238`).
  Renewal needs the Installation service administrator's principal ID, which the bootstrap files do not hold: an open item
  for step 3. oce-svc needs the Installation-level key, because Namespace keys cannot create Namespaces (`OCE/docs/reference/authentication/service-api-keys.md:245-246`, `OCE/docs/reference/api.md:7127-7131`).
- Agents reach only public IPv4 on TCP/443. A workspace base URL on localhost, a private IP or plain http fails (`r88-step3-design.md:467`).
- Embedded Agents are for development only: every deploy needs `development: true`, and tools could read the model key
  (`OCE/docs/reference/agents/deployment.md:58-61`). OCE's production placement is Dedicated Codex + OpenShell
  (`OCE/docs/guides/deploy/production-agents.md:115-120`). The design's Dedicated OpenClaw + OpenShell (`r88-step3-design.md:464`)
  is not on OCE's documented path. Still open.
- Memory: each running Embedded Agent requests 2560Mi, with a 4Gi limit (`OCE/docs/guides/deploy/installation-profiles.md:54,58`).
  `OCE_MAX_RUNNING_AGENTS` is one global cap: 1 at 7.65 GiB, 2 at 12 GiB, 3 at 16 GiB (`r88-step3-design.md:140`).

Kubernetes and cloud must-haves (all planned):
- Cluster: Kubernetes 1.35 or later (supported minimum), IPv4, enforced NetworkPolicy, and node pools labeled `oce-role=control` and `oce-role=agents`
  (`OCE/docs/guides/deploy/kubernetes.md:24-35`). Envoy Gateway 1.8.5+ or 1.9.2+, Gateway API and cert-manager, installed by us
  (`OCE/docs/guides/deploy/workspace-routing.md:43-57`).
- Images: built from the pinned commit and referenced by `@sha256`, with pull access on each node. The published stable image `338537b` does not match the pin
  (`r88-step3-design.md:461`; `OCE/docs/guides/deploy/private-registry-images.md:196-204`).
- OCC's own PostgreSQL: 18.6 (validated) or 17.11 (checks pass); other versions unqualified. Separate app and migrator roles
  and `sslmode=verify-full` (`OCE/docs/reference/settings/operations.md:45-58`).
- Helm values: `auth.baseUrl` (HTTPS Console origin), `agentNativeAdmin.domain` (always required), `api.clients` including
  `{namespace: doublea, podLabels: {app: oce-svc}}`, `channelEgress.enabled: false`, and `cluster.cidrs`/`database.cidrs` as exact
  /32 addresses (`OCE/deploy/helm/openclaw-enterprise/values.yaml:55-56,127-134,300-342,369-371`).
- oce-svc: `OCC_URL=http://openclaw-enterprise-api.<ns>.svc.cluster.local:8080` (`templates/service.yaml:4,15`), and
  `OCC_API_KEY` from a Secret. Today `k8s/apps/services.yaml:94-99` has neither. Its `DATABASE_URL` is not read by
  `services/oce-svc/app/config.py:18-23`.
- Each `dw-<ws>` Namespace needs 3 tenant RoleBindings, made outside OCE, before it is `ready`
  (`OCE/docs/guides/deploy/production-agents.md:69-76`). With R91 the Pod `oce-tenants` makes
  them, in OCE's own namespaces only (`services/oce-svc/manifests/base/tenants.yaml`).
- Codex runs: a container per run locally, a Pod per run on Kubernetes (`SANDBOX_DRIVER`, R91).

Doc drift left: `AGENTS.md:16` (no k3d exception yet, unlike the `specs/local-dev.md` header; waits for the user's approval)
and `r88-step3-design.md:292` (says `KEY_FILE` and a Console-issued key; the script reads `OCC_KEY_FILE`, and the Console
cannot issue keys).
