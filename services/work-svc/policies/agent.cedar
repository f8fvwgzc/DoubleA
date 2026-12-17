// AI agents are users (users.kind = agent) in Role::"agent" (R23). They are members like people, so
// member.cedar applies to them too. These rules narrow and extend that. oce-svc and the agents get the
// result from work-svc (`authz.rules`); agents carry no allow/deny lists of their own (R24).
// An agent's platform writes (R86) are also checked with the person who started the run as principal: both must
// be allowed (features/agent_actions.py). These rules only decide the agent's half.

// Agents never administer: no platform, no management, no labels or views. They do create teams and projects
// like a member (R86); the team's owner is then the person who asked, never the agent.
@id("agent-no-admin")
forbid (
  principal in DoubleA::Role::"agent",
  action in [DoubleA::Action::"platform", DoubleA::Action::"manage", DoubleA::Action::"create"],
  resource
)
unless { action == DoubleA::Action::"team.create" || action == DoubleA::Action::"project.create" };

// Agents create projects only in teams they are members of (R86).
@id("agent-project-own-team")
forbid (principal in DoubleA::Role::"agent", action == DoubleA::Action::"project.create", resource is DoubleA::Team)
unless { principal in resource };

// Agents save artifacts on issues of teams they are members of.
@id("agent-artifacts")
permit (principal in DoubleA::Role::"agent", action == DoubleA::Action::"artifact.create", resource is DoubleA::Issue)
when { principal in resource.team };

// Read-only tools: anywhere in the workspace.
@id("agent-tools-read")
permit (principal in DoubleA::Role::"agent", action in DoubleA::Action::"tools.read", resource)
when { context has workspace && resource in context.workspace };

// Writing tools: only inside projects the agent is a member of.
@id("agent-tools-write")
permit (principal in DoubleA::Role::"agent", action in DoubleA::Action::"tools.write", resource is DoubleA::Project)
when { principal in resource };

// Running code (exec, shell, spawn): only inside projects the agent is a member of, and only ever in the per-run
// sandbox container of oce-svc (R54; Codex approvals still ask a person before writes). Elsewhere: denied.
@id("agent-tools-run")
permit (principal in DoubleA::Role::"agent", action in DoubleA::Action::"tools.run", resource is DoubleA::Project)
when { principal in resource };
