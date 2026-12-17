/** English: agentForm — the create/edit agent dialog. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  dialog: {
    newTitle: "New agent",
    editTitle: (name: string) => `Edit ${name}`,
    desc: "An agent is a workspace member. Cedar decides what it may do in the teams it joins.",
    submit: "Create agent",
  },
  fields: {
    name: "Name",
    key: "Key",
    keyHint: "Lowercase and dashes. Fixed once saved.",
    description: "Description",
    harness: "Harness",
    harnessHint: "Its tools, limits and sandbox.",
    teams: "Teams",
    skills: "Skills",
  },
  /** Harness choices, keyed by the `label` of each entry in agentDraft.ts HARNESS. */
  harness: {
    chat: "Chat: answers, reads issues",
    plan: "Plan: proposes tasks",
    code: "Code: works in a sandbox",
  },
  teams: {
    notOwner: "You don't own this team",
    emptyAdmin: "No teams yet: the agent joins none.",
    emptyOwner: "You own no team: ask a workspace admin.",
  },
  /** The prompt profile: field labels are keyed by the profile field (AgentProfileFields FIELDS). */
  profile: {
    title: "Profile (optional)",
    hint: "Leave empty and the description becomes the role. Lists take one item per line.",
    role: "Role",
    goals: "Goals",
    do: "Do",
    dont: "Don't",
    output_format: "Output format",
  },
  enhance: {
    button: "Improve with AI",
    running: "Improving…",
    tooShort: "Describe the agent in a few words first.",
    filled: "Filled in from the AI suggestion. Review it before saving.",
    diff: "See the prompt change",
  },
  errors: {
    keyTaken: "Another agent has this key. Pick another.",
    noTeam: "Pick a team you own. An agent with no team needs a workspace admin.",
    open: "Could not open the agent",
  },
  /** R90: the agent's own model and effort in OpenClaw Enterprise. */
  model: {
    label: "Model",
    effort: "Effort",
    default: "Workspace default",
    off: (id: string) => `${id} (not enabled)`,
    hint: "OpenClaw Enterprise runs this agent on this model.",
    notEnabled: "This model is no longer enabled. Pick another one.",
  },
  /** R90: proposals (R32) come from agents an admin marks here. */
  designer: {
    label: "May design new agents",
    hint: "It can design new agents when someone uses Ask on this page.",
  },
  oce: {
    pending: "Saved. OpenClaw Enterprise will be updated when it is back",
  },
};
