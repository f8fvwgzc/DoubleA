/** English: thread — the chat messages (Agent page and side panel) and the chat side panel (R82). */
export default {
  label: "Messages",
  loading: "Loading messages…",
  loadFailed: "Could not load the messages.",
  thinking: "The agent is thinking",
  openRun: "Open run",
  jump: "Jump to latest",
  attachments: "Attachments",
  approval: {
    title: "Approval needed",
    tool: (tool: string) => `Tool: ${tool}`,
    waiting: "Waiting for a member to answer.",
    /** Read out by screen readers when a card appears. */
    announce: (what: string) => `Approval needed: ${what}`,
  },
  panel: {
    label: "Agent chat",
    pick: (title: string) => `Switch chat: ${title}`,
    newChat: "New chat",
    pinned: "Pinned",
    recent: "Recent",
    openPage: "Open on the Agent page",
    close: "Close chat",
    empty: "Ask an agent about your work.",
    emptyIssue: (identifier: string) => `Ask an agent about ${identifier}.`,
  },
};
