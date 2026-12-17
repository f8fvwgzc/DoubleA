// Artifacts (agent run outputs on issues and tasks) are never public (R13):
// visible to the issue's team, or only to its project. workspace_admin and team_owner read them
// through their broader rules; guests never (guest.cedar).
@id("artifact-team")
permit (principal, action == DoubleA::Action::"artifact.read", resource is DoubleA::Artifact)
when { resource.visibility == "team" && principal in resource.team };

@id("artifact-project")
permit (principal, action == DoubleA::Action::"artifact.read", resource is DoubleA::Artifact)
when { resource.visibility == "project" && resource has project && principal in resource.project };
