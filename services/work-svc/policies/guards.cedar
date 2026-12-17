// Guards: forbids win over every permit in every other file.

// Tenant boundary: the caller is a member of the active workspace and only touches things inside it.
// The platform console touches Platform only.
@id("tenant-boundary")
forbid (principal, action, resource)
unless {
  resource is DoubleA::Platform ||
  (context has workspace && principal in context.workspace && resource in context.workspace)
};

// NON_AGENTIC=TRUE: no agentic action for anyone, and agents can do nothing at all.
@id("non-agentic-actions")
forbid (principal, action in DoubleA::Action::"agentic", resource)
unless { context.agentic };

@id("non-agentic-agents")
forbid (principal in DoubleA::Role::"agent", action, resource)
unless { context.agentic };
