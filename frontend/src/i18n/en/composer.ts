/** English: composer. The chat composer of the Agent page and the side panel (R82), and its pickers. */
export default {
  sending: "Sending…",
  label: "Message to the agent",
  /** `who`: the chosen agent's name, else `agent.any`. */
  placeholder: (who: string, ws: string) => `Ask ${who} about work in ${ws}…`,
  placeholderAny: (who: string) => `Ask ${who} about your work…`,
  send: "Send",
  stop: "Stop the reply",
  agent: {
    label: "Agent",
    pick: (name: string) => `Agent: ${name}`,
    none: "No active agents",
    /** No agent chosen (R89): the server picks the first one that fits. */
    auto: "Automatic",
    /** The placeholder's `who` while no agent is chosen. */
    any: "an agent",
  },
  approval: {
    label: "Approvals",
    pick: (mode: string) => `Approvals: ${mode}`,
    ask: "Ask before actions",
    askDesc: "Pauses before each action for your OK.",
    auto: "Approve on my behalf",
    autoShort: "Auto-approve",
    autoDesc: "Approves its own actions, never beyond what the agent is allowed.",
  },
  /** The chosen agent's model and effort, read-only (R90: OCE fixes them per agent). */
  model: {
    workspaceDefault: "Workspace default",
    /** `model`: the workspace's default model. */
    workspaceDefaultIs: (model: string) => `Workspace default (${model})`,
    /** "Automatic", or an agent whose model is not known yet. */
    byAgent: "Set by the agent",
    /** The chip's accessible name and tooltip; `what`: the model and effort it shows. */
    about: (what: string) => `Model: ${what}. Set on the agent in Organization → Agents.`,
    aboutAuto: "Model: set by the agent that answers, in Organization → Agents.",
  },
  scope: {
    label: "Scope",
    pick: (path: string) => `Scope: ${path}`,
    workspace: "Workspace",
    whole: "Whole workspace",
    teams: "Teams",
    teamsFailed: "Couldn't load the teams.",
    wholeTeam: (key: string) => `All of ${key}`,
    projects: "Projects",
    noProjects: "No projects",
    projectsFailed: "Couldn't load the projects.",
    iterations: "Iterations",
    noIterations: "No current or upcoming iterations",
    iterationsFailed: "Couldn't load the iterations.",
    iteration: (n: number) => `Iteration ${n}`,
    current: "Current",
  },
  skills: {
    label: (n: number) => (n > 0 ? `Skills (${n})` : "Skills"),
    pick: (n: number) => (n > 0 ? `Skills: ${n} selected` : "Skills: none selected"),
    title: "Skills for this chat",
    none: "No skills in the registry yet.",
    manage: "Manage skills",
    max: (n: number) => `At most ${n} skills per chat.`,
  },
  attach: {
    add: "Attach files",
    remove: (name: string) => `Remove ${name}`,
    uploading: "Uploading…",
    unavailable: "File attachments are not available yet. The message is sent without this file.",
    failed: "The upload failed. The message is sent without this file.",
    tooBig: (max: string) => `Larger than ${max}: not attached.`,
    tooMany: (n: number) => `At most ${n} files per message: not attached.`,
  },
};
