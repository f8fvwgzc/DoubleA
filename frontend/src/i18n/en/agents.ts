/** English: agents. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  page: {
    newAgent: "New agent",
    empty: "No agents yet",
    emptyHint: "Create the first one with New agent.",
    list: "Agents",
    recentRuns: "Recent runs",
    setupOpenAI: "Set up OpenAI first",
  },
  /** OpenClaw Enterprise (R90): the agents card's header line and each agent's state there. */
  oce: {
    connected: "OpenClaw Enterprise: connected",
    notConnected: "OpenClaw Enterprise: not connected",
    slots: (running: number, max: number) => `${running} of ${max} running`,
    openConsole: "Open Console",
    loadFailed: "Couldn't load the OpenClaw state",
    stopped: "In OpenClaw: stopped",
    starting: "Starting…",
    running: "Running",
    failed: (reason: string) => `Cannot start: ${reason}`,
    failedBare: "Cannot start",
    absent: (reason: string) => `Not in OpenClaw: ${reason}`,
    absentBare: "Not in OpenClaw",
    console: "Open in OpenClaw Console",
  },
  /** No agent in the workspace (R89: none is built in). */
  none: {
    title: "No agents yet",
    create: "Create one in Organization",
    ask: "Ask a workspace admin to create one.",
  },
  /** Agent setup on /organization (R82). */
  org: {
    desc: "Agents are workspace members that follow Cedar rules. Create each one with New agent.",
    pageDesc: "Agents, the skill registry and integrations for this workspace.",
    loadFailed: "Couldn't load the agents.",
  },
  row: {
    disabled: "Disabled",
    disable: "Disable",
    disableTitle: (name: string) => `Disable ${name}?`,
    disableBody: "It takes no new runs and leaves its teams' work alone. Its history stays.",
    rules: (allow: string, deny: string) => `Cedar allows tools: ${allow} · denies: ${deny}`,
    none: "none",
  },
  proposals: {
    label: "Agent proposals",
    heading: "Proposed agents",
    team: "team",
    skills: (skills: string) => `Skills: ${skills}`,
    profile: "Profile",
    accept: (name: string) => `Create ${name}`,
    reject: "Reject",
    seeRun: "See the run",
  },
  /** Ask the agent that may design agents (R32, R90). */
  ask: {
    label: "Design a new agent",
    ask: "Ask",
    message: "Describe the agent you need",
    placeholder: "Describe the agent you need, e.g. a reviewer for the API team…",
    failed: "Couldn't load the agent designer.",
  },
  runTask: {
    title: "Run task",
    sandbox: "The agent works in a sandbox. You can watch it live, steer it, pause or stop it.",
    agent: "Agent",
    agentHint: "Automatic picks an agent that fits code work.",
    repository: "Repository",
    noRepo: "No repository (save a patch)",
    repoStatus: (name: string, status: string) => `${name} (${status})`,
    repoHint: "With a repository the agent opens a pull request.",
    starting: "Starting…",
    submit: "Run task",
  },
};
