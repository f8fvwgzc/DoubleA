import { createStore } from "solid-js/store";
import { DEFAULT_SETTINGS, type ChatSettings, type Chat } from "./types";

// The chat store's state (R82); store.ts is its API for the screens, merge.ts takes in what the server sends.

/** "missing": the server has no such chat (404); "error": the read failed otherwise (outage, 5xx). */
export type NumberState = "loading" | "missing" | "error";
export type ListState = "loading" | "ready" | "error";
export type State = {
  chats: Record<string, Chat>;
  pins: string[];
  /** Per workspace, so a scope or agent picked in one workspace never leaks into another. */
  drafts: Record<string, ChatSettings>;
  /** Per workspace; none: not read yet, or stale (read again when the workspace's chats show). */
  lists: Record<string, ListState | undefined>;
  /** "ws:number" → a chat being fetched for /agent/:convoId, or one the server does not have. */
  numbers: Record<string, NumberState | undefined>;
};

export const fresh = (): ChatSettings => ({ ...DEFAULT_SETTINGS, skills: [], scope: {} });
export const [state, setState] = createStore<State>({
  chats: {},
  pins: [],
  drafts: {},
  lists: {},
  numbers: {},
});

/**
 * Server ids of chats deleted here or by a `deleted` frame: a list read that started before the delete must not
 * bring them back. A failed DELETE takes its id out again.
 */
export const gone = new Set<string>();

export const drop = (s: State, id: string) => {
  delete s.chats[id];
  s.pins = s.pins.filter((x) => x !== id);
};
