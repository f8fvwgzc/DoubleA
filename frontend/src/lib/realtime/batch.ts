import type { QueryClient, QueryKey } from "@tanstack/solid-query";

/** Live frames: how long to collect a burst before refetching. */
const PAUSE_MS = 100;
/**
 * A query still fetching after this long is invalidated anyway (cancel + restart: the fetch may hang).
 * Once per key: the restarted fetch is left to finish, so a slow network still gets its data.
 */
const MAX_WAIT_MS = 30_000;

/**
 * Coalesces the realtime invalidations of one connection (R65), so a burst refetches each query once
 * instead of once per frame (invalidateQueries cancels and restarts a fetch in flight: 300 catch-up
 * frames were 300 full issue-list GETs).
 * - `hold()` while catching up (before "ready"): keys only collect; `release()` refetches each one once.
 * - Live frames: collected for PAUSE_MS, then refetched.
 * - A query that is fetching right now waits for that fetch to end, then refetches: that fetch may have
 *   read the data before the change (cancelRefetch: false would keep its stale answer as fresh).
 */
export function batcher(qc: QueryClient) {
  const pending = new Map<string, { key: QueryKey; since: number }>();
  const forced = new Set<string>(); // cut off a fetch of this key; wait for the next one to end
  let timer: ReturnType<typeof setTimeout> | undefined;
  let held = false;

  const schedule = () => {
    if (!held && timer === undefined && pending.size > 0) timer = setTimeout(flush, PAUSE_MS);
  };
  function flush() {
    clearTimeout(timer);
    timer = undefined;
    for (const [id, p] of pending) {
      const busy = qc.isFetching({ queryKey: p.key }) > 0;
      if (busy && (forced.has(id) || Date.now() - p.since < MAX_WAIT_MS)) continue;
      if (busy) forced.add(id);
      else forced.delete(id);
      pending.delete(id);
      void qc.invalidateQueries({ queryKey: p.key });
    }
    schedule();
  }

  return {
    /** Refetch the queries under this key (active ones; inactive ones are only marked stale). */
    add(key: QueryKey) {
      const id = JSON.stringify(key);
      if (!pending.has(id)) pending.set(id, { key, since: Date.now() });
      schedule();
    },
    hold() {
      held = true;
      clearTimeout(timer);
      timer = undefined;
    },
    release() {
      held = false;
      flush();
    },
  };
}

export type Invalidate = (key: QueryKey) => void;
