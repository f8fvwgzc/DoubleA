/** English: members. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  email: "Email to invite",
  emailPlaceholder: "name@company.com",
  role: "Role",
  invite: "Invite",
  invited: (email: string) => `Invited ${email}`,
  agent: "Agent",
  pageDesc: "People and agents with access to this workspace.",
  inviteTitle: "Invite people",
  inviteDesc: "Add someone by email and choose their role.",
  listTitle: "Workspace members",
  loadFailed: "Couldn't load the members.",
  count: (n: number) => (n === 1 ? "1 member" : `${n} members`),
  roles: {
    platform_admin: "Platform admin",
    workspace_admin: "Workspace admin",
    member: "Member",
    guest: "Guest",
  },
};
