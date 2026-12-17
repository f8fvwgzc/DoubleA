/** English: console. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  workspaces: "Workspaces",
  users: "Users",
  required: "Required.",
  ws: {
    name: "Name",
    namePlaceholder: "Workspace name",
    slug: "Slug",
    slugInvalid: "2–79 lowercase letters, numbers or dashes.",
    adminEmail: "Workspace admin email (optional)",
    create: "Create workspace",
    created: "Created",
    done: (name: string) => `Workspace ${name} created`,
    empty: "No workspaces yet.",
  },
  user: {
    email: "Email",
    name: "Name",
    password: "Initial password",
    platformAdmin: "Platform admin",
    create: "Create user",
    done: (email: string) => `User ${email} created`,
    agent: "Agent",
    disabled: "Disabled",
    empty: "No users yet.",
  },
};
