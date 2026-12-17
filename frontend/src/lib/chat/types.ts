import { AUTO_AGENT } from "~/lib/agents/consts";
/** Agent chats (R82): one shape for the Agent page, the side panel and live voice. */

/** "ask": the run waits for the person on each approval; "auto": it approves itself, inside Cedar only. */
export type Approval = "ask" | "auto";

/** Where the chat is about: the workspace (empty), or a team, project and iteration inside it. */
export type Scope = { team_id?: string; project_id?: string; iteration_id?: string };

/** What the next message is sent with. Each chat keeps its own; a new chat starts from the draft. */
export type ChatSettings = {
  agent_key: string;
  /** Stored, not sent: the agent's own model and effort answer (R90, OCE fixes them per Agent). */
  model: string | null;
  effort: string | null;
  skills: string[];
  approval: Approval;
  scope: Scope;
};

/** An issue or task the chat is about. `id` is known only for a chat started here (sent once, on its first message). */
export type ChatRef = { id?: string; identifier: string; title: string };

/** An approval the run waits on while approval is "ask" (server frame `approval`, R82). */
export type PendingApproval = { run_id: string; approval_id: string; tool: string; summary: string };

export type ChatMsg = {
  id: string;
  /** "note": a muted line from the app itself, such as "Stopped". */
  who: "me" | "agent" | "error" | "approval" | "note";
  text: string;
  runId?: string;
  attachments?: { id: string; name: string }[];
  approval?: PendingApproval;
  /** The reply waits for OCE to start its agent, or for a free agent slot (R90): shown until its first text. */
  deploying?: Deploying;
};

/** Chat frame `deploying` (run event `agent.deploying`, R90); `name` is the agent's (empty: unknown). */
export type Deploying = { name: string; reason: "starting" | "waiting" };

export type Chat = ChatSettings & {
  /** Local key: the server's id, or "new-…" for a chat whose first message has not started yet. */
  id: string;
  /** The server's chat id (work-svc creates the chat on its first message: the `started` frame names it). */
  serverId?: string;
  /** The URL is /agent/<number> (R79, R85: no UUIDs in URLs); 0 until the server gives one. */
  number: number;
  ws: string;
  /** Empty until the first message names it. */
  title: string;
  pinned: boolean;
  issue: ChatRef | null;
  task: ChatRef | null;
  project: { id: string; name: string; slug?: string } | null;
  messages: ChatMsg[];
  /** A reply is streaming. */
  busy: boolean;
  /** Messages fetched from the server (a chat from the list comes without them). */
  loaded: boolean;
  updated_at: number;
};

export const DEFAULT_SETTINGS: ChatSettings = {
  agent_key: AUTO_AGENT, // none is built in (R89): the composer shows "Automatic" and the server picks
  model: null,
  effort: null,
  skills: [],
  approval: "ask",
  scope: {},
};
