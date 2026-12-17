import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import { defaultShouldDehydrateQuery, QueryClient, type Query } from "@tanstack/solid-query";
import { del, get, set } from "idb-keyval";

/**
 * Query cache persisted to IndexedDB (R16). A reload paints from disk at once, then refetches
 * stale queries in the background. Objects are stored as-is (structured clone, no JSON).
 */
export const CACHE_VERSION = "doublea-v3"; // v3: config + agentic data no longer persisted
const IDB_KEY = "doublea.query-cache";
/** IndexedDB can hang (Safari after an update, a blocked upgrade): never wait longer than this to paint. */
const READ_TIMEOUT_MS = 3000;

/**
 * IndexedDB, or memory when it is missing or broken (private modes, storage blocked, quota).
 * Every call resolves: a storage problem costs the instant paint, never the app.
 */
const memory = new Map<string, unknown>();
let idb = typeof indexedDB !== "undefined";
async function safe<T>(op: () => Promise<T>, fallback: () => T, disableOnError = false): Promise<T> {
  if (idb) {
    try {
      return await op();
    } catch {
      if (disableOnError) idb = false;
    }
  }
  return fallback();
}
const withTimeout = <T>(p: Promise<T>): Promise<T> =>
  Promise.race([
    p,
    new Promise<T>((_, reject) => setTimeout(() => reject(new Error("idb timeout")), READ_TIMEOUT_MS)),
  ]);

const storage = {
  getItem: (k: string) =>
    safe(
      () => withTimeout(get(k)),
      () => memory.get(k),
      true,
    ),
  setItem: (k: string, v: unknown) =>
    safe(
      () => set(k, v),
      () => void memory.set(k, v),
    ),
  removeItem: (k: string) =>
    safe(
      () => del(k),
      () => void memory.delete(k),
    ),
};

export const persister = createAsyncStoragePersister({
  storage,
  key: IDB_KEY,
  throttleTime: 1000,
  serialize: (data) => data as unknown as string,
  deserialize: (data) => data as unknown as ReturnType<typeof JSON.parse>,
});

/**
 * Retry once for network errors, 5xx, 408 and 429. Any other 4xx is an answer, not a hiccup: retrying
 * it only holds Suspense longer (a 404 behind a route waited a minute). Duck-typed `status` so this
 * file does not import the API client (client → auth → persist would be a cycle).
 */
const retry = (count: number, e: unknown) => {
  const status = (e as { status?: number } | null)?.status;
  const answered = status !== undefined && status >= 400 && status < 500 && status !== 408 && status !== 429;
  return !answered && count < 1;
};

/** Agentic data under ["ws", ws, <kind>, …]: never written to disk. */
const AGENTIC_WS = new Set(["agents", "agent-proposals", "agent", "skills", "runs", "run-number"]);
/**
 * What may go to IndexedDB. Never the config: a cached `non_agentic: false` would show agentic UI
 * after an admin set NON_AGENTIC=TRUE, until /config answers (or for a day offline). Never agentic
 * data (runs, agents, proposals, chat), so turning agents off leaves nothing of them on disk.
 */
const persistable = (key: readonly unknown[]) => {
  if (key[0] === "config" || key[0] === "run" || key[0] === "agent") return false;
  return !(key[0] === "ws" && AGENTIC_WS.has(key[2] as string));
};

export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      gcTime: 24 * 60 * 60_000,
      retry,
      networkMode: "offlineFirst",
      refetchOnWindowFocus: true,
    },
    mutations: { networkMode: "offlineFirst" },
  },
});

export const persistOptions = {
  persister,
  maxAge: 24 * 60 * 60_000,
  // A deploy keeps the disk cache (instant paint). It is dropped only when the API shape changes
  // (hash of openapi/work-svc.json, set in vite.config.ts) or when CACHE_VERSION is bumped by hand.
  buster: `${CACHE_VERSION}:${__API_HASH__}`,
  // Mutations are never persisted: they have no mutationKey/default mutationFn to resume with.
  // Optimistic rows saved mid-flight are refetched after restore (Providers' onSuccess).
  dehydrateOptions: {
    shouldDehydrateMutation: () => false,
    shouldDehydrateQuery: (q: Query) => defaultShouldDehydrateQuery(q) && persistable(q.queryKey),
  },
};

/** On logout: drop memory + disk cache so the next user never sees old data. */
export async function clearCache() {
  queryClient.clear();
  memory.clear();
  // Disk too, even after a fallback to memory (a slow read must not leave the old user's cache there).
  await Promise.resolve()
    .then(() => withTimeout(del(IDB_KEY)))
    .catch(() => undefined);
  // Realtime resume points belong to the old cache; start the next session "from now".
  try {
    Object.keys(localStorage)
      .filter((k) => k.startsWith("doublea.sync."))
      .forEach((k) => localStorage.removeItem(k));
  } catch {
    /* storage blocked: nothing saved there */
  }
}
