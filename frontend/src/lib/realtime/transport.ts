import { authFetch } from "~/api/client";
import { authStore } from "~/stores/auth";
import { readSse } from "../sse";

/** One frame of work-svc's realtime stream (same shape over WebSocket and SSE). */
export type Frame = {
  type: "sync" | "notification" | "reset" | "ready" | "ping" | "agent_chat";
  sync_id?: number;
  entity?: string;
  id?: string;
  action?: string;
  changes?: Record<string, unknown>;
  data?: Record<string, unknown> | null;
};
export type Transport = "ws" | "sse";

/** Why a connection ended; the loop in ./connection decides what comes next. */
export type End =
  | { reason: "drop"; detail: string } // network, server restart, watchdog: back off and retry
  | { reason: "auth"; used: string } // token refused (WS 4401): renew, then reconnect at once
  | { reason: "denied" } // no access to the workspace (WS 4403, HTTP 403): stop
  | { reason: "signedOut" }; // no session any more: stop

export type Hooks = {
  signal: AbortSignal;
  onFrame: (f: Frame) => void;
  /** Anything received (frames, pings, SSE comments): feeds the watchdog. */
  onActivity: () => void;
};

const drop = (detail: string): End => ({ reason: "drop", detail });
const TYPES = new Set<string>(["sync", "notification", "reset", "ready", "ping", "agent_chat"]);

/** A frame, or null for anything unknown or malformed (skipped, never fatal). */
function parse(raw: unknown): Frame | null {
  try {
    const f = JSON.parse(String(raw)) as Frame | null;
    return f && typeof f === "object" && TYPES.has(f.type) ? f : null;
  } catch {
    return null;
  }
}

/**
 * SSE over fetch: authFetch sends the bearer token and, on a 401, renews it and retries once.
 * Resolves when the stream ends, never rejects.
 */
export async function openSse(ws: string, since: number, h: Hooks): Promise<End> {
  const url = `/api/v1/stream?${new URLSearchParams({ ws, since: String(since) })}`;
  try {
    const res = await authFetch(url, {
      headers: { Accept: "text/event-stream" },
      cache: "no-store",
      signal: h.signal,
    });
    if (!res.ok || !res.body) {
      res.body?.cancel().catch(() => undefined);
      if (res.status === 401) return authStore.getState().token ? drop("401") : { reason: "signedOut" };
      if (res.status === 403) return { reason: "denied" };
      return drop(`http ${res.status}`);
    }
    h.onActivity();
    for await (const m of readSse(res.body, h.onActivity)) {
      const f = parse(m.data);
      if (f) h.onFrame(f);
    }
    return drop("eof");
  } catch (e) {
    return drop(e instanceof Error ? e.message : String(e));
  }
}

/** WebSocket: the first frame authenticates. Resolves when the socket closes, never rejects. */
export function openWs(ws: string, since: number, token: string, h: Hooks): Promise<End> {
  return new Promise<End>((resolve) => {
    if (h.signal.aborted) return resolve(drop("aborted"));
    let sock: WebSocket;
    try {
      sock = new WebSocket(`${location.origin.replace(/^http/, "ws")}/api/v1/ws`);
    } catch (e) {
      return resolve(drop(String(e))); // e.g. refused by the page's CSP
    }
    let left = false; // we closed it: drop anything still queued
    const onAbort = () => {
      left = true;
      sock.close(1000);
      resolve(drop("aborted"));
    };
    h.signal.addEventListener("abort", onAbort, { once: true });
    sock.addEventListener("open", () => {
      h.onActivity();
      sock.send(JSON.stringify({ type: "auth", token, ws, since }));
    });
    sock.addEventListener("message", (e: MessageEvent) => {
      if (left) return;
      h.onActivity();
      const f = parse(e.data);
      if (f) h.onFrame(f);
    });
    sock.addEventListener("close", (e: CloseEvent) => {
      h.signal.removeEventListener("abort", onAbort);
      if (e.code === 4401) resolve({ reason: "auth", used: token });
      else if (e.code === 4403) resolve({ reason: "denied" });
      else resolve(drop(`close ${e.code}`));
    });
  });
}
