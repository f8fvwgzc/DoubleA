import { createStore } from "zustand/vanilla";
import { prefsStore } from "~/stores/prefs";
import { select } from "~/stores/solid";

export type LiveStatus = "connecting" | "live" | "offline";
export type LiveTransport = "ws" | "sse";
type Live = {
  status: LiveStatus;
  /** The transport in use now (may differ from the saved preference after a fallback). */
  transport: LiveTransport;
  /** WebSocket was chosen but can't reach the server, so this page session uses SSE. */
  fallback: boolean;
};

/** Realtime connection state (zustand, R63/R65). Read it through the accessors below. */
export const liveStore = createStore<Live>()(() => ({
  status: "connecting",
  transport: prefsStore.getState().realtime,
  fallback: false,
}));

export const liveStatus = select(liveStore, (s) => s.status);
export const liveTransport = select(liveStore, (s) => s.transport);
export const liveFallback = select(liveStore, (s) => s.fallback);
export const setLive = (patch: Partial<Live>) => liveStore.setState(patch);
