# oce-svc control API (R91, R92)

Any project can use OpenClaw Enterprise (OCE) and Codex through oce-svc, without DoubleA's work-svc.
How to call and deploy it: **[services/oce-svc/docs/OCE-API.md](../services/oce-svc/docs/OCE-API.md)** (the one API document).
This file: what it must do, and how it is built. Plans: [r91-oce-control-api.md](../aidlc-docs/construction/plans/r91-oce-control-api.md),
[r92-proactive-agents.md](../aidlc-docs/construction/plans/r92-proactive-agents.md).

## Must
1. `/v1` configures: OpenAI key, agents, Codex plugins, skills, sandboxes, service adapters, repositories, authz-svc.
2. Three modes: **ask** an agent (OCE), **assign tasks** (Codex), and **proactive** (R92): agents reach people first, through
   Slack, Google Chat or a webhook, at set times, by the tool `notify`, or when something happened. Limits are an admin's.
3. The task scheduler is oce-svc's: OCE has timers for single prompts only. Prerequisites, parallel runs, priorities,
   retries, review by a person, hand-over of results and changes.
4. Namespaces separate teams and projects; a client key sees only its own.
5. Before anything starts, and before each tool call, the authz-svc is asked. No answer = no. A task of kind `ask` counts as
   a question (`run.start`) too, with all that the caller makes the agent read; a command is judged without Codex's `/bin/bash -lc`.
6. In Kubernetes everything is configured after one command, with OCE's published images. OCE is never changed.
7. `NON_AGENTIC=TRUE` switches `/v1` off as well.
8. Without `OCE_ADMIN_KEY` there is no `/v1`. DoubleA works as before.
9. A message is kept until it was sent or can never be; no time of a schedule runs twice; a channel's secret goes to its own
   address only (R92).
10. All of it can be tried on one computer: `make oce-one CMD=up`, then `make oce-try` (R92).

## How
```
/v1 (app/control/)  Gate: on? who? small enough? ─▶ routes ─▶ features ─▶ runners
  auth, schemas, errors        clients, scopes, closed payloads, one error shape
  namespaces, agents, catalog  oce.spaces, oce.agents, oce.skills, oce.harness_profiles, oce.resources
  runs                         ask → features/runs.start → queue → runners/oce.py (OCC chat)
  tasks                        oce.task_groups, oce.tasks → features/task_engine.py → queue → runners/codex.py
  bootstrap                    the YAML file, applied at start
  channels                     oce.resources (kind channel); oce.deliveries → features/delivery.py → Slack, Google Chat, webhook
  schedules                    oce.schedules → control/timer.py → features/runs.start, like an ask
```

| Part | Where | Rule |
|---|---|---|
| Namespace | `oce.spaces`; its id stands where a workspace id does | one OCE Namespace `dw-<hex>` each, by the sync of R90 |
| Keys of agents, skills, sandboxes | stored as `<key>-<12 hex of the namespace id>` | the tables are shared with DoubleA, whose screens never show them |
| Secrets | Fernet (`OCE_SECRETS_KEY`), write-only | cut out of every answer, event and log |
| Outgoing addresses | `app/utils/egress.py` | https and public, unless the operator lists the host; the checked IP is the one that is used. Model calls, web search and pull requests resolve the name again: https with the certificate checked and no redirects protect them |
| Scheduler | `app/features/task_engine.py` | Postgres holds the state; one writer per namespace (advisory lock); a run's id follows from task and attempt, so nothing starts twice |
| Work between tasks | `app/runners/workspace.py` | a task starts from its prerequisites' commits, merged; conflict markers are told to the task, which fails when some are left; work that was cleaned up and never pushed: 409 |
| Schedules | `app/control/timer.py`, `app/utils/cron.py` | worked on under the row lock; the run's id follows from schedule and due time; the answer is stored for the channels in the transaction that closes the run |
| What is told | `app/features/notices.py` | the message is stored in the transaction of what it tells (outbox) |
| Sending | `app/features/delivery.py` | claimed with SKIP LOCKED and a lease; at least once, with an id; 10 tries in a day at most; one message a second per Slack and Google Chat channel |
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
