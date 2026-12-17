import type { QueryClient } from "@tanstack/solid-query";
import { keys } from "~/api/keys";
import { chatsStale } from "~/lib/chat/events";
import { authStore, ensureFresh, refresh } from "~/stores/auth";
import { prefsStore } from "~/stores/prefs";
import { applyFrame } from "./apply";
import { batcher } from "./batch";
import { setLive } from "./status";
import { backoff, lastSync, saveSync, sleeper, watchdog } from "./timing";
import { openSse, openWs, type End, type Hooks, type Transport } from "./transport";

/** No frame, ping or byte for this long: the connection is dead even if the socket says otherwise. */
const STALE_MS = 45_000;
/** WebSocket attempts that end before "ready", in a row, before trying SSE. */
const WS_TRIES = 2;

/*
 * WebSocket fallback, for this page session only (the saved preference is never changed).
 * `wsFails` counts WS attempts that ended before "ready". After WS_TRIES the loop tries SSE; once SSE
 * reaches "ready" the fallback sticks. If SSE fails too, the server is down rather than WS blocked,
 * so the next attempt goes back to WebSocket.
 */
let wsFails = 0;
let sseProven = false;

/** The preference changed: start over with what the user chose. */
export function resetFallback() {
  wsFails = 0;
  sseProven = false;
}

function pickTransport(): Transport {
  const want = prefsStore.getState().realtime;
  const fallback = want === "ws" && (wsFails >= WS_TRIES || sseProven);
  const transport: Transport = want === "ws" && !fallback ? "ws" : "sse";
  setLive({ transport, fallback });
  return transport;
}

export type Connection = {
  /** Reconnect now with fresh state (identity changed). Wakes a stopped loop too. */
  restart: () => void;
  /** Close and stay closed until restart() (the token belongs to another workspace). */
  park: () => void;
  /** Close for good. */
  stop: () => void;
};

/**
 * One workspace's realtime loop: connect, apply frames to the query cache, reconnect.
 * Token renewal never restarts it; the token is read again at each connect.
 */
export function connect(qc: QueryClient, ws: string): Connection {
  const run = new AbortController();
  const nap = sleeper();
  const batch = batcher(qc);
  let conn: AbortController | undefined;
  let gen = 0;
  let attempt = 0;
  let renewed = false; // renewed the token once since the last "ready": a second 4401 backs off
  let parked = false;
  let kicked = false;
  let wasLive = false; // reached "ready" before: the next "ready" ends a gap

  async function attemptOnce(transport: Transport): Promise<{ end: End; ready: boolean }> {
    const id = ++gen;
    const c = (conn = new AbortController());
    let ready = false;
    const dog = watchdog(STALE_MS, () => c.abort());
    batch.hold(); // frames before "ready" are catch-up: refetch each query once, at "ready"
    const hooks: Hooks = {
      signal: c.signal,
      onActivity: dog.feed,
      onFrame: (f) => {
        // A frame from a connection we already left (old workspace, session or socket): ignore it.
        if (id !== gen || c.signal.aborted || run.signal.aborted) return;
        if (f.type === "ready") {
          ready = true;
          attempt = 0;
          renewed = false;
          if (transport === "ws") wsFails = 0;
          else if (wsFails >= WS_TRIES) sseProven = true;
          setLive({ status: "live" });
          // Notifications and agent-chat frames aren't replayed by catch-up: after a gap, refetch both.
          if (wasLive) {
            batch.add(keys.notifications(ws));
            chatsStale(ws);
          }
          wasLive = true;
        }
        if (typeof f.sync_id === "number") saveSync(ws, f.sync_id);
        try {
          applyFrame(qc, ws, f, batch.add);
        } catch (e) {
          console.error("realtime frame", e); // one bad frame must not kill the stream
        }
        if (f.type === "ready") batch.release();
      },
    };
    try {
      let end: End;
      if (transport === "sse") end = await openSse(ws, lastSync(ws), hooks);
      else {
        const used = await ensureFresh();
        if (!used) end = { reason: "signedOut" };
        else if (c.signal.aborted) end = { reason: "drop", detail: "aborted" };
        else end = await openWs(ws, lastSync(ws), used, hooks);
      }
      return { end, ready };
    } finally {
      dog.stop();
      c.abort();
      batch.release(); // the cursor already moved past the frames applied so far
    }
  }

  /** What to do after a connection ended. true = reconnect at once, false = back off first. */
  async function settle(end: End, ready: boolean, transport: Transport): Promise<boolean> {
    if (end.reason === "signedOut" || end.reason === "denied") {
      parked = true; // no retry: only a new identity (restart) or another workspace starts again
      return true;
    }
    if (end.reason === "auth" && !renewed) {
      renewed = true;
      const fresh = await refresh(end.used).catch(() => undefined); // undefined: offline or 5xx
      if (fresh === null) parked = true; // the session is over
      if (fresh !== undefined) return true;
    }
    if (end.reason === "drop" && !ready && navigator.onLine && !run.signal.aborted) {
      if (transport === "ws") return ++wsFails === WS_TRIES; // switch to SSE without waiting
      if (wsFails >= WS_TRIES && !sseProven) wsFails = 0; // both fail: the server is down, not WS
    }
    return false;
  }

  async function loop() {
    while (!run.signal.aborted) {
      if (parked || !authStore.getState().token) {
        setLive({ status: "offline" });
        await nap.sleep(Infinity, run.signal, false);
        continue;
      }
      if (!navigator.onLine) {
        setLive({ status: "offline" });
        await nap.sleep(Infinity, run.signal, true);
        continue;
      }
      const transport = pickTransport();
      setLive({ status: "connecting" });
      kicked = false;
      const { end, ready } = await attemptOnce(transport);
      if (run.signal.aborted) return;
      // kicked: we closed it on purpose (restart/park), so neither count a failure nor back off.
      if (kicked || (await settle(end, ready, transport)) || kicked) continue;
      setLive({ status: "offline" });
      await nap.sleep(backoff(attempt++), run.signal, true);
    }
  }

  const kick = () => {
    kicked = true;
    conn?.abort();
    nap.wake();
  };
  void loop();
  return {
    restart: () => {
      attempt = 0;
      renewed = false;
      parked = false;
      kick();
    },
    park: () => {
      parked = true;
      kick();
    },
    stop: () => {
      run.abort();
      conn?.abort();
    },
  };
}
