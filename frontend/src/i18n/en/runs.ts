/** English: runs (agent run drawer, live log, approvals). Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  /** One label per run status; `connecting` while the status is not known yet. */
  status: {
    queued: "Queued",
    running: "Running",
    waiting: "Needs approval",
    paused: "Paused",
    succeeded: "Succeeded",
    failed: "Failed",
    canceled: "Canceled",
    connecting: "Connecting",
  },
  /** Run kinds, shown next to the agent key. */
  kind: {
    chat: "chat",
    propose: "propose",
    plan: "plan",
    code: "code",
  },
  drawer: {
    label: "Agent run",
    title: (n?: number) => `Run #${n ?? ""}`,
    pause: "Pause",
    resume: "Resume",
    stop: "Stop",
    notFound: "Run not found",
  },
  /** Live stream connection, in the drawer header. */
  conn: {
    connecting: "Connecting…",
    live: "Live",
    reconnecting: "Reconnecting…",
    done: "Ended",
    error: "Stream unavailable",
  },
  list: {
    heading: "Agent runs",
    active: (n: number) => `${n} active`,
    run: "Run",
  },
  log: {
    latest: "Latest",
    waiting: "Waiting for the first event",
    queued: (runner?: string) => `Queued on ${runner ?? "runner"}`,
    started: (model?: string, effort?: string) =>
      `Started${model ? ` on ${model}` : ""}${effort ? ` · ${effort} effort` : ""}`,
    /** OCE starts the run's agent first (R90); the chat's pending reply says the same. */
    starting: (name?: string) => `Starting ${name ?? "the agent"} in OpenClaw Enterprise…`,
    slotWait: "Waiting for a free agent slot…",
    workspace: (branch?: string) => `Workspace ready${branch ? ` on branch ${branch}` : ""}`,
    paused: "Paused",
    resumed: "Resumed",
    error: "Error",
    userQueued: "Sent after the current answer",
    pullRequest: (branch: string) => `Pull request on ${branch}`,
    proposed: "Proposed a new agent:",
    finished: (status: string) => `Run ${status.toLowerCase()}`,
  },
  trace: {
    done: "Done",
    cwd: (cwd: string) => `in ${cwd}`,
    noOutput: "No output yet.",
    exit: (code: number) => `exit ${code}`,
    fileChange: "file change",
    allChanges: "All changes so far",
    noChanges: "No changes.",
    args: "Arguments",
    waiting: "Waiting for the result…",
    result: "Result",
  },
  /** What a file change does, before its path. */
  change: {
    add: "add",
    delete: "delete",
    update: "update",
    edit: "edit",
  },
  approval: {
    files: "The agent wants to change files",
    command: "The agent wants to run a command",
    waiting: "Waiting for the person who started the run.",
    accept: "Accept",
    decline: "Decline",
  },
  /** An approval's answer, once given. */
  decision: {
    accept: "Accepted",
    acceptForSession: "Accepted for this run",
    decline: "Declined",
    cancel: "Canceled",
  },
  composer: {
    label: "Message to the running agent",
    steer: "Steer the agent…",
    note: "Add a note for when it resumes…",
    send: "Send message",
  },
};
