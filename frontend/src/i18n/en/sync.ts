/** English: sync — realtime connection state and the toasts of saving changes (queries / mutations). */
export default {
  /** Realtime connection (sidebar dot, Settings). */
  status: {
    live: "Live",
    connecting: "Connecting…",
    offline: "Offline",
    over: (transport: string) => `Realtime over ${transport}`,
    fallback: "WebSocket isn't reachable, so this session uses SSE.",
  },
  /** Why a request failed: the description line of an error toast. */
  error: {
    network: "Can't reach DoubleA. Check your connection.",
    offline: "You're offline. Try again once you're back online.",
    server: "DoubleA ran into a problem. Please try again.",
    session: "Your session has ended. Please sign in again.",
    forbidden: "You don't have permission to do that.",
    notFound: "It no longer exists. It may have been deleted.",
    unknown: "Something went wrong.",
  },
  /** What failed: the title of an error toast. The change shown on screen was undone. */
  failed: {
    issueUpdate: "Couldn't update the issue",
    issueCreate: "Couldn't create the issue",
    issueDelete: "Couldn't delete the issue",
    taskCreate: "Couldn't add the task",
    taskUpdate: "Couldn't update the task",
    comment: "Couldn't post your comment",
    markRead: "Couldn't mark as read",
    runStart: "Couldn't start the run",
    runAction: "The run didn't accept that",
    runOpen: "Couldn't open the run",
    agentDisable: "Couldn't disable the agent",
    proposal: "Couldn't save your decision",
    openaiRemove: "Couldn't remove the OpenAI connection",
    githubRemove: "Couldn't remove the GitHub App",
    modelsSave: "Couldn't save the models",
    modelsRefresh: "Couldn't refresh the model list",
    repoSync: (name: string) => `Couldn't sync ${name}`,
    repoRemove: (name: string) => `Couldn't remove ${name}`,
  },
  /** Success toasts. */
  done: {
    issueCreated: (identifier: string) => `${identifier} created`,
    agentDisabled: "Agent disabled",
    agentSaved: (name: string) => `Saved ${name}`,
    agentCreated: "Agent created",
    proposalRejected: "Proposal rejected",
  },
};
