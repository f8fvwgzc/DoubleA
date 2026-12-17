/** Timing and resume helpers of the realtime loop: backoff, watchdog, interruptible sleep, sync_id. */

/** Full-jitter exponential backoff: a random wait in 0…min(cap, base·2^n). */
export const backoff = (n: number, base = 1_000, cap = 30_000) =>
  Math.random() * Math.min(cap, base * 2 ** Math.min(n, 16));

/**
 * Calls `onStale` once when nothing was received for `ms`. `feed()` on every byte; it only stores a
 * time, so a busy stream costs no timer churn. A suspended tab that wakes past the deadline reconnects.
 */
export function watchdog(ms: number, onStale: () => void) {
  let last = Date.now();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const check = () => {
    const idle = Date.now() - last;
    if (idle >= ms) onStale();
    else timer = setTimeout(check, ms - idle);
  };
  timer = setTimeout(check, ms);
  return {
    feed: () => void (last = Date.now()),
    stop: () => clearTimeout(timer),
  };
}

/**
 * One pause at a time that ends early on abort or `wake()`. With `network`, it also ends when the
 * browser comes back online or the tab is shown again (reconnect at once instead of waiting out a backoff).
 */
export function sleeper() {
  let poke: (() => void) | undefined;
  return {
    wake: () => poke?.(),
    sleep(ms: number, signal: AbortSignal, network: boolean): Promise<void> {
      return new Promise((resolve) => {
        const onVisible = () => document.visibilityState === "visible" && done();
        const timer = Number.isFinite(ms) ? setTimeout(() => done(), ms) : undefined;
        function done() {
          clearTimeout(timer);
          signal.removeEventListener("abort", done);
          removeEventListener("online", done);
          document.removeEventListener("visibilitychange", onVisible);
          poke = undefined;
          resolve();
        }
        poke = done;
        if (signal.aborted) return done();
        signal.addEventListener("abort", done);
        if (!network) return;
        addEventListener("online", done);
        document.addEventListener("visibilitychange", onVisible);
      });
    },
  };
}

/*
 * Resume point per workspace: the last sync_id seen. -1 = "from now" (a client that just loaded
 * everything). clearCache() in ~/lib/persist removes these keys on sign-out. Memory backs up storage
 * that is blocked (Safari "Block All Cookies"), so a reconnect still resumes within this page.
 */
const KEY = (ws: string) => `doublea.sync.${ws}`;
const memory = new Map<string, number>();

export function lastSync(ws: string): number {
  try {
    const v = localStorage.getItem(KEY(ws));
    const n = Number(v);
    return v !== null && Number.isFinite(n) ? n : -1;
  } catch {
    return memory.get(ws) ?? -1;
  }
}

export function saveSync(ws: string, id: number) {
  memory.set(ws, id);
  try {
    localStorage.setItem(KEY(ws), String(id));
  } catch {
    /* storage blocked: memory only */
  }
}
