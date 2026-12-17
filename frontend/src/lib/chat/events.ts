/**
 * Realtime `agent_chat` frames (R82: only on the owner's user channel). A tiny module with no imports, so the
 * realtime client can hand frames over without pulling the chat code into the first load; lib/chat/sync.ts
 * listens while chats are on screen.
 */
export type AgentChatFrame = {
  /** "stale" never comes from the server: the lists may have missed frames (see chatsStale). */
  action: "created" | "updated" | "deleted" | "pins" | "stale";
  id: string | null;
  data?: unknown;
};

const listeners = new Set<(ws: string, f: AgentChatFrame) => void>();

export function onAgentChat(fn: (ws: string, f: AgentChatFrame) => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export const emitAgentChat = (ws: string, f: AgentChatFrame) => listeners.forEach((fn) => fn(ws, f));

/**
 * The chat lists may be out of date (realtime `reset`, a gap in the connection, a failed pin write): `ws` reads
 * its list again, other workspaces read theirs when they show next.
 */
export const chatsStale = (ws: string) => emitAgentChat(ws, { action: "stale", id: null });
