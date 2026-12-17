// team_owner: the member who created the team. Owns the team and everything in it: invites workspace
// members (people or agents), creates projects, assigns project leads, reads the team's artifacts.
@id("team-owner-team")
permit (principal in DoubleA::Role::"team_owner", action, resource is DoubleA::Team)
when { principal.owner_of.contains(resource) }
unless { action in DoubleA::Action::"tools" };

@id("team-owner-content")
permit (principal in DoubleA::Role::"team_owner", action, resource)
when { resource has team && principal.owner_of.contains(resource.team) }
unless { action in DoubleA::Action::"tools" };
