import type { QueryClient } from "@tanstack/solid-query";
import { authStore, claims, identity } from "~/stores/auth";
import { prefsStore } from "~/stores/prefs";
import { connect, resetFallback, type Connection } from "./connection";

export { liveFallback, liveStatus, liveTransport, type LiveStatus, type LiveTransport } from "./status";

/*
 * Realtime sync (R65): WebSocket by default (Settings can pick SSE), SSE when WebSocket can't get
 * through, a 45 s watchdog, full-jitter backoff, token renewal on a 4401 close, resume from the last
 * sync_id so nothing is missed. One connection per page, whoever asks for it.
 */
type Active = {
  qc: QueryClient;
  ws: string;
  conn: Connection;
  users: number;
  timer?: ReturnType<typeof setTimeout>;
};
let active: Active | undefined;

/**
 * Keep the workspace's realtime connection open until the returned function is called. Asking again
 * for the same workspace reuses it (an effect that re-runs doesn't reconnect); another one replaces it.
 */
export function startRealtime(qc: QueryClient, ws: string): () => void {
  if (active && active.ws === ws && active.qc === qc) {
    clearTimeout(active.timer);
    active.users++;
  } else {
    active?.conn.stop();
    active = { qc, ws, conn: connect(qc, ws), users: 1 };
  }
  const mine = active;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    if (--mine.users > 0) return;
    // Close on the next tick: a stop-then-start for the same workspace keeps the open connection.
    mine.timer = setTimeout(() => {
      if (mine.users > 0) return;
      mine.conn.stop();
      if (active === mine) active = undefined;
    });
  };
}

/*
 * Restart only when who we are changes (login, role switch, sign-out), never on token renewal: the
 * identity is user|role|workspace, the same for every renewed token. A token that can't read this
 * stream's workspace (another workspace, platform_admin with none, signed out) parks it: reconnecting
 * with it would be refused (4401 → renew → sign-out). The shell then starts the right stream, if any.
 */
let who = identity();
const offAuth = authStore.subscribe((s) => {
  const next = identity();
  if (next === who) return;
  who = next;
  if (claims(s.token).ws !== active?.ws) active?.conn.park();
  else active?.conn.restart();
});

// Another transport chosen in Settings: use it now, and give WebSocket a fresh chance.
const offPrefs = prefsStore.subscribe((s, prev) => {
  if (s.realtime === prev.realtime) return;
  resetFallback();
  active?.conn.restart();
});

import.meta.hot?.dispose(() => {
  offAuth();
  offPrefs();
  active?.conn.stop();
});
