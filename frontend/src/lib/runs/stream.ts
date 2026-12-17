import { createEffect, createSignal, on, onCleanup } from "solid-js";
import { createStore, produce, reconcile } from "solid-js/store";
import { useQueryClient } from "@tanstack/solid-query";
import { authFetch } from "~/api/client";
import { keys } from "~/api/keys";
import { oceKeys } from "~/api/queries/oce";
import { sleeper, watchdog } from "~/lib/realtime/timing";
import { useSession } from "~/lib/session";
import { readSse } from "~/lib/sse";
import { applyEvent, emptyLog, type EventData, type RunEvent } from "./log";

export type StreamState = {
  state: "connecting" | "live" | "reconnecting" | "done" | "error";
  detail?: string;
};

/** oce-svc sends `: ping` every 15 s: three missed pings mean a dead (half-open) connection. */
const STALL_MS = 45_000;

/** A JSON string, or FastAPI's `{detail}` (a string, or a 422's list of `{msg}`), as plain text. */
export const sseText = (data: string): string => {
  try {
    const v = JSON.parse(data);
    const d = typeof v === "string" ? v : v?.detail;
    if (Array.isArray(d))
      return (
        d
          .map((x) => x?.msg)
          .filter(Boolean)
          .join(", ") || data
      );
    return typeof d === "string" ? d : data;
  } catch {
    return data;
  }
};

/**
 * Follow a run's SSE stream with `authFetch` (bearer + CSRF, one refresh on 401; EventSource can't send
 * headers). Resumable: every reconnect sends `Last-Event-ID` = the last applied `seq`, and the server
 * replays only what came after.
 * Ends on `run.finished`, a 4xx answer, or `signal` abort; anything else (a stalled connection included)
 * reconnects with backoff.
 */
export async function followRun(
  runId: string,
  o: {
    after: () => number;
    onEvent: (e: RunEvent) => void;
    onState: (s: StreamState) => void;
    signal: AbortSignal;
  },
) {
  let delay = 1_000;
  const nap = sleeper();
  while (!o.signal.aborted) {
    let finished = false;
    // One controller per attempt: the run's signal ends everything, the watchdog only this connection
    // (started before the fetch, so a request that hangs before its headers is covered too).
    const attempt = new AbortController();
    const stop = () => attempt.abort();
    o.signal.addEventListener("abort", stop, { once: true });
    const dog = watchdog(STALL_MS, stop);
    try {
      const res = await authFetch(`/api/v1/agentic/runs/${runId}/stream`, {
        headers: { "Last-Event-ID": String(o.after()), Accept: "text/event-stream" },
        signal: attempt.signal,
      });
      if (res.status >= 400 && res.status < 500) {
        return o.onState({ state: "error", detail: sseText(await res.text()) });
      }
      if (!res.ok || !res.body) throw new Error(`stream answered ${res.status}`);
      o.onState({ state: "live" });
      for await (const m of readSse(res.body, dog.feed)) {
        // Frames without an id are the relay's own (`oce-svc unreachable`): drop and resume.
        if (m.id === undefined) {
          if (m.event === "error") throw new Error(sseText(m.data));
          continue;
        }
        o.onEvent({
          seq: Number(m.id),
          type: m.event,
          data: (JSON.parse(m.data || "{}") ?? {}) as EventData,
        });
        delay = 1_000;
        if (m.event === "run.finished") finished = true;
      }
      if (finished) return o.onState({ state: "done" });
      o.onState({ state: "reconnecting" });
    } catch (e) {
      if (o.signal.aborted) return;
      // A watchdog abort has no useful message: the state alone says it.
      o.onState({ state: "reconnecting", detail: attempt.signal.aborted ? undefined : (e as Error).message });
    } finally {
      dog.stop();
      o.signal.removeEventListener("abort", stop);
    }
    // Ends early on abort, when the browser is back online, or when the tab is shown again.
    await nap.sleep(delay, o.signal, true);
    delay = Math.min(delay * 2, 15_000);
  }
}

/** Live log of one run: a fine-grained store fed by `followRun`. Resets when the run id changes. */
export function useRunStream(runId: () => string | undefined) {
  const qc = useQueryClient();
  const s = useSession();
  const [log, setLog] = createStore(emptyLog());
  const [conn, setConn] = createSignal<StreamState>({ state: "connecting" });
  createEffect(
    on(runId, (id) => {
      setLog(reconcile(emptyLog()));
      setConn({ state: "connecting" });
      if (!id) return;
      const ctl = new AbortController();
      void followRun(id, {
        after: () => log.seq,
        signal: ctl.signal,
        onState: setConn,
        onEvent: (e) => {
          setLog(produce((d) => applyEvent(d, e)));
          // Lists and the run detail have no realtime feed: refresh them when the state changes.
          if (/^run\.|^approval\./.test(e.type)) {
            void qc.invalidateQueries({ queryKey: keys.run(id) });
            if (e.type === "run.finished") void qc.invalidateQueries({ queryKey: keys.runs(s.wsId() ?? "") });
            // An agent starting in OCE (R90), or done: its badge moves (and the status poll starts).
            if (e.type === "agent.deploying" || e.type === "run.finished")
              void qc.invalidateQueries({ queryKey: oceKeys.status(s.wsId() ?? "") });
          }
        },
      });
      onCleanup(() => ctl.abort());
    }),
  );
  return { log, conn };
}
