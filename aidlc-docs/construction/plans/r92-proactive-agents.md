# R92: agents that reach people first

Requirement: R92. Spec: [specs/oce-control-api.md](../../../specs/oce-control-api.md). For users:
[OCE-API.md](../../../services/oce-svc/docs/OCE-API.md#proactive).

## Decisions
| Question | Decision | Why |
|---|---|---|
| OCE's own automations? | No: schedules live in oce-svc | They refuse service keys (a person's session is needed) and send the result nowhere (`delivery.mode: none`) |
| OCE's own Slack channel? | Not used | One Slack app per agent, a separate Envoy fleet in the cluster, set up by hand in the Console |
| Where are channels stored? | `oce.resources`, kind `channel` | The same encrypted secret and the same rule: a secret never moves to another address |
| When is a message sent? | Stored in `oce.deliveries` in the transaction of what it tells, sent by a loop | A restart loses nothing; at least once, with an id to tell doubles |
| Two instances? | A delivery is claimed with SKIP LOCKED and a lease; a schedule's run id follows from its time | Nothing starts twice |
| Missed times? | One run for all of them | No flood after a pause |
| Previous run still going? | That time is left out | Runs of one schedule never pile up |
| Answers from Slack? | Not now | Needs a public address or a socket per Slack app |

## Steps
- [x] Tables, migration
- [x] Channels: Slack, Google Chat, webhook; test call
- [x] Deliveries: outbox, retries, list
- [x] Schedules: cron, interval, once
- [x] Tool `notify`
- [x] Events to channels
- [x] Filter task groups and runs by metadata
- [x] Fix the findings of the review
- [x] Bootstrap, document, tests, check on a cluster

## Checked (2026-12-22)
- About 1000 unit tests and 212 tests of the control API; ruff, black, line limits.
- A new k3d cluster by `make oce-one CMD=up`: real Codex in Pods, dependent tasks, an approval, a schedule, messages to a fake
  Slack; stop, start, upgrade, a second `up` that restarts nothing.
- An independent review of the finished code: 18 findings, all fixed and tested.
- **Not checked:** a real OpenAI key (so an OCE agent's own answer), the real Slack and Google Chat, a Linux computer.
