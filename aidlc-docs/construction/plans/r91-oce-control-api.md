# R91: oce-svc control API for any service

Requirement: R91. Spec: [specs/oce-control-api.md](../../../specs/oce-control-api.md). The API document other projects
read: [services/oce-svc/docs/OCE-API.md](../../../services/oce-svc/docs/OCE-API.md).

## Decisions
| Question | Decision | Why |
|---|---|---|
| Can OCE schedule dependent tasks? | No, oce-svc does it | OCC has cron automations per Agent only; its contract has no jobs, queues or dependencies |
| Where do settings live without work-svc? | Schema `oce`, secrets encrypted (Fernet) | oce-svc must run alone in another project |
| How are tenants separated? | One control namespace = one OCE Namespace `dw-<hex>` | Reuses the R90 sync; a control namespace id takes the place of a workspace id |
| Same agent key in two namespaces? | Stored as `<key>-<12 hex of the namespace>` | `oce.agents.key` and the OCE Agent name are global |
| Authorization format | OpenID AuthZEN evaluation request and answer | A standard shape: any policy service can answer it |
| authz-svc down | Deny (or ask a person, if configured) | Never open by accident |
| OCE images | Channel `latest`, resolved to digests and pinned in the cluster | The published `stable` is too old; our pinned source commit has no image |
| OCE's service key | Made for 365 days by the installer, renewed in its last 60 | The bootstrap key ends after 30 days; OCE cannot extend one |
| Sandbox in Kubernetes | One Pod per run in oce-svc's own namespace, behind a model proxy | Pod Security `restricted` allows no inner sandbox; the OpenAI key must not be in the Pod |
| Codex plugins | Codex's own marketplace + plugin install, per agent | Verified in the sandbox image, 2026-12-20 |
| Who gives OCE its rights in new team namespaces? | Pod `oce-tenants`, fenced by an admission policy | OCE needs three RoleBindings per namespace; rights on the whole cluster were too much |
| Databases in the cluster | Own namespace `oce-data` with default-deny, or `OCE_DATA=external` | A sandbox Pod or an agent must never reach them |
| Conflicts between tasks | A task fails while git's markers are left in its files | Else the next tasks, or a pull request, would be built on them |
| One release back | A database newer than the image is left alone (`app/migrate.py`) | A bad release can be undone without restoring a dump |

## Steps
- [x] Read the OCC contract, the Codex app-server schema and the current service
- [x] Tables, encryption, API clients, errors
- [x] Namespaces, OpenAI, agents, skills, plugins, sandboxes, service adapters, repositories
- [x] authz-svc adapter at tool calls, Codex approvals and starts
- [x] Task groups: validation, scheduling, context between tasks, retries, review
- [x] Bootstrap file
- [x] Kubernetes: image, manifests, sandbox pods, OCE install script
- [x] OCE-API.md, checked against the OpenAPI of the app by a test
- [x] Tests, live check on a new k3d cluster with OCE's published images (bundled and external databases, removal, upgrade), adversarial reviews
- [x] Push to main
