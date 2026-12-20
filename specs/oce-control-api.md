# oce-svc control API (R91)

Any project can use OpenClaw Enterprise (OCE) and Codex through oce-svc, without DoubleA's work-svc.
How to call and deploy it: **[services/oce-svc/docs/OCE-API.md](../services/oce-svc/docs/OCE-API.md)** (the one API document).
This file: what it must do, and how it is built. Plan: [r91-oce-control-api.md](../aidlc-docs/construction/plans/r91-oce-control-api.md).

## Must
1. `/v1` configures: OpenAI key, agents, Codex plugins, skills, sandboxes, service adapters, repositories, authz-svc.
2. Two modes: **ask** an agent (OCE) and **assign tasks** (Codex), each with limits that an admin sets.
3. The task scheduler is oce-svc's: OCE has timers for single prompts only. Prerequisites, parallel runs, priorities,
   retries, review by a person, hand-over of results and changes.
4. Namespaces separate teams and projects; a client key sees only its own.
5. Before anything starts, and before each tool call, the authz-svc is asked. No answer = no. A task of kind `ask` counts as
   a question (`run.start`) too, with all that the caller makes the agent read; a command is judged without Codex's `/bin/bash -lc`.
6. In Kubernetes everything is configured after one command, with OCE's published images. OCE is never changed.
7. `NON_AGENTIC=TRUE` switches `/v1` off as well.
8. Without `OCE_ADMIN_KEY` there is no `/v1`. DoubleA works as before.

## How
```
/v1 (app/control/)  Gate: on? who? small enough? ─▶ routes ─▶ features ─▶ runners
  auth, schemas, errors        clients, scopes, closed payloads, one error shape
  namespaces, agents, catalog  oce.spaces, oce.agents, oce.skills, oce.harness_profiles, oce.resources
  runs                         ask → features/runs.start → queue → runners/oce.py (OCC chat)
  tasks                        oce.task_groups, oce.tasks → features/task_engine.py → queue → runners/codex.py
  bootstrap                    the YAML file, applied at start
```

| Part | Where | Rule |
|---|---|---|
| Namespace | `oce.spaces`; its id stands where a workspace id does | one OCE Namespace `dw-<hex>` each, by the sync of R90 |
| Keys of agents, skills, sandboxes | stored as `<key>-<12 hex of the namespace id>` | the tables are shared with DoubleA, whose screens never show them |
| Secrets | Fernet (`OCE_SECRETS_KEY`), write-only | cut out of every answer, event and log |
| Outgoing addresses | `app/utils/egress.py` | https and public, unless the operator lists the host; the checked IP is the one that is used. Model calls, web search and pull requests resolve the name again: https with the certificate checked and no redirects protect them |
| Scheduler | `app/features/task_engine.py` | Postgres holds the state; one writer per namespace (advisory lock); a run's id follows from task and attempt, so nothing starts twice |
| Work between tasks | `app/runners/workspace.py` | a task starts from its prerequisites' commits, merged; conflict markers are told to the task, which fails when some are left; work that was cleaned up and never pushed: 409 |
| Events of `/v1` | `told` in `app/control/runs.py` | the stored events of DoubleA, shown with the names that the rest of `/v1` uses |
| Sandbox in Kubernetes | `app/runners/sandbox.py` | one Pod per run: no service account token, no OpenAI key, network by NetworkPolicy |
| Model calls of a sandbox | `app/features/model_proxy.py` | with the run's own key; only its model, no hosted tools |
| What one run may take | `app/runners/disk.py`, `app/runners/codex.py`, `app/features/mcp.py` | its folder (`SANDBOX_DISK`), live command output (2 MB), tool calls at once (8) |
| Deployment | `services/oce-svc/manifests/`, `scripts/oce_k8s/` | `make oce-k8s CMD=up`; inputs and images are noted in ConfigMap `oce-system/oce-release` |
| Rights of OCE's teams | `manifests/base/tenants.yaml` | Pod `oce-tenants` makes three RoleBindings in each `oce-<15 hex>` namespace; an admission policy keeps it there |
| Migrations | `app/migrate.py` | before each start, one at a time. A database newer than the image is left alone, so one release back starts: **a migration must keep the release before it working** |

## Tests
- `tests/`: rules, schemas, crypto, egress, workspace, plugins; `test_api_doc.py` fails when the document is behind the code.
- `tests/control/`: a real oce-svc process with its own database, fake OpenAI, Codex, authz-svc and a service
  (`make oce-itest`).
