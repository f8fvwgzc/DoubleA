// platform_admin: the platform console only (create and list workspaces, manage users).
// Workspace content needs a workspace login role (the role picker).
@id("platform-admin")
permit (
  principal in DoubleA::Role::"platform_admin",
  action in DoubleA::Action::"platform",
  resource is DoubleA::Platform
);
