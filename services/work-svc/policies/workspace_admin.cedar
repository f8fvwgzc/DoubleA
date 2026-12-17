// workspace_admin: everything inside the active workspace (guards.cedar keeps it there).
// Agent tools are decided only by agent.cedar.
@id("workspace-admin")
permit (principal in DoubleA::Role::"workspace_admin", action, resource)
when { context has workspace && resource in context.workspace }
unless { action in DoubleA::Action::"tools" };
