// Members: people and agents invited into the workspace. Some rules also cover guests and admins.

// Everyone in the workspace reads its teams, projects and issues. Artifacts are not "read" (artifact.cedar).
@id("workspace-read")
permit (principal, action in DoubleA::Action::"read", resource)
when { context has workspace && resource in context.workspace };

// Members create teams (and become their team_owner), labels and views.
@id("member-create")
permit (principal in DoubleA::Role::"member", action in DoubleA::Action::"create", resource is DoubleA::Workspace)
when { context has workspace && resource == context.workspace };

// Members create projects in any team of their workspace (user, 2026-12-17, R81). Guests and agents: no
// (guest.cedar and agent.cedar forbid the "manage" group, which holds project.create).
@id("member-project-create")
permit (principal in DoubleA::Role::"member", action == DoubleA::Action::"project.create", resource is DoubleA::Team)
when { context has workspace && resource in context.workspace };

// Team members work on their team's issues and tasks.
@id("team-member-work")
permit (principal, action in DoubleA::Action::"work", resource)
when { resource has team && principal in resource.team };

// Anyone in the workspace comments on its issues (guests included).
@id("comment")
permit (principal, action == DoubleA::Action::"comment.create", resource is DoubleA::Issue)
when { context has workspace && resource in context.workspace };

// Anyone in the workspace asks agents for help: chat, task proposals, runs (guests: no, guest.cedar).
@id("agent-use")
permit (principal, action == DoubleA::Action::"agent.use", resource)
when { context has workspace && resource in context.workspace };
