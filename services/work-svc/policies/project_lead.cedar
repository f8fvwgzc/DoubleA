// project_lead: set by the team owner. Runs the project: edits it, its milestones and its issues.
@id("project-lead")
permit (
  principal in DoubleA::Role::"project_lead",
  action in [DoubleA::Action::"project.update", DoubleA::Action::"milestone.write", DoubleA::Action::"issue.create"],
  resource is DoubleA::Project
)
when { principal.lead_of.contains(resource) };

@id("project-lead-issues")
permit (principal in DoubleA::Role::"project_lead", action in DoubleA::Action::"work", resource is DoubleA::Issue)
when { resource has project && principal.lead_of.contains(resource.project) };
