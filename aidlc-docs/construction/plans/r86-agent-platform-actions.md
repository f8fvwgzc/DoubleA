# Plan — R86 agents do a member's work through chat

Requirement: [R86](../../inception/requirements.md). Specs: [auth](../../../specs/auth.md) (rule), [api](../../../specs/api.md)
(RPC), [agent-runs](../../../specs/agent-runs.md) §3 and [oce-svc runs.md](../../../services/oce-svc/docs/runs.md#tools) (tools).

## Decisions
- **Rule:** an agent write is allowed only when Cedar allows it for the agent AND for the person who started the run,
  both on the real resource, on every call. The run token carries the person (`by`).
- The person owns a team the agent creates; the agent joins as a member. Agents create projects only in their own
  teams. No delete tool (set Canceled). Still no admin actions, labels or views for agents.
- Writes reuse the REST route functions with the agent as principal, so checks, activity rows, realtime events and
  notifications are the same as in the UI.
- Propose runs keep proposing: work-svc drops the R86 actions from their rules.

## Steps
- [x] R86 in requirements.md
- [x] work-svc: `by` in run tokens (`utils/run_tokens.py`, `agent_runs.start_run`), `principal.for_person`
- [x] work-svc: `policies/agent.cedar` (`agent-no-admin` lets `team.create` / `project.create` through,
      `agent-project-own-team`), `authz.rules` reports `project.create`, `issue.create`, `issue.update`, `task.write`
      when allowed on one team / project / issue of the scope (probe issues)
- [x] work-svc: `features/agent_actions.py` — `teams.list/get/create`, `projects.list/create`, `issues.create/update`
      (incl. move within the team), `tasks.list/create/update`; comment checks the person too
- [x] oce-svc: `features/platform_tools.py` (10 tools) hooked into `features/tools.py`; writes in `ASK_FIRST`
      (`runners/approval.py`, with summaries); `/mcp` asks too (`features/mcp.py`)
- [x] Tests: work-svc `test_cedar.py` (+19 cases, rules), `test_agent_actions.py` (31); oce-svc
      `test_platform_tools.py` (11), `test_tools.py` / `test_mcp.py` updated. work-svc 257, oce-svc 75 passed
- [x] Live on :8100 with real run tokens: team, project, issue, task, update, move-free update; refusals for a guest
      person, a person outside the team and an agent outside the team; activity rows with the agent as actor
- [x] Real chat run on :8100: it got all 10 new tools; the model turn failed (workspace OpenAI account has no credits)
- [ ] A real chat turn that calls the tools (needs OpenAI credits), incl. an `approval: ask` card on :5173 (superseded by R88: chat runs also wait for OpenClaw Enterprise, not connected yet)
- [ ] docs-site: RPC sections for the 10 new work-svc methods (EN + JA), agents/tools pages (`docs:check`)
