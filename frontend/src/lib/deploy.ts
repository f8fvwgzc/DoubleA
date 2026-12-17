import { createRoot, createSignal } from "solid-js";
import { queryClient } from "./persist";

/**
 * Deploy safety (R66). A deploy replaces the hashed chunks, so a tab opened before it fails on its next
 * lazy import. Then, if /version.json shows a newer build, `updateReady` turns on. No reload from here:
 * the failed import may be only a hover/focus route preload or the Japanese warm-up, with a draft on
 * screen. A page that failed to render reloads once (RouteBoundary, guarded per build: never a loop);
 * otherwise Root takes the update on the next navigation. Both wait until online and no save is in
 * flight (offline, a full load ends on the browser's error page). Open tabs also poll /version.json.
 */
const GUARD = "doublea.reload-for";
const POLL_MS = 10 * 60_000;

/** "checking": a chunk failed and we ask the server; "reloading": a reload is on its way. */
export type DeployState = "idle" | "checking" | "reloading";

const [state, setState] = createRoot(() => createSignal<DeployState>("idle"));
/** Boundaries show a skeleton instead of an error while this is not "idle". */
export const deployState = state;
/** A newer build is live. Root reloads on the next navigation. */
export const [updateReady, setUpdateReady] = createRoot(() => createSignal(false));

const [online, setOnline] = createRoot(() => createSignal(navigator.onLine));
const [saves, setSaves] = createRoot(() => createSignal(0));

/**
 * Reload for an update only online and between saves (a reload would cut off an in-flight mutation, an
 * upload included). Reactive, so an effect can wait for it; isMutating() is read directly because the
 * mutation cache notifies `saves` a tick late.
 */
export const canReloadNow = () =>
  updateReady() && online() && saves() === 0 && queryClient.isMutating() === 0;

/** Lazy import failures: Chrome, Firefox, Safari, and Vite's CSS preload. */
export const isChunkError = (e: unknown) =>
  /dynamically imported module|Importing a module script failed|error loading dynamically imported module|Unable to preload CSS/i.test(
    String((e as Error | undefined)?.message ?? e),
  );

const guard = {
  // Storage blocked: act as if we already tried, so a failing reload can never loop.
  get: () => {
    try {
      return sessionStorage.getItem(GUARD);
    } catch {
      return __APP_VERSION__;
    }
  },
  set: (v: string) => {
    try {
      sessionStorage.setItem(GUARD, v);
    } catch {
      /* blocked */
    }
  },
};

/** Hard reload at most once per build; false when we already tried. */
export function reloadOnce(): boolean {
  if (guard.get() === __APP_VERSION__) return false;
  guard.set(__APP_VERSION__);
  setState("reloading");
  location.reload();
  return true;
}

/** The build the server has now, or null when it can't be reached. */
async function liveVersion(): Promise<string | null> {
  try {
    const r = await fetch("/version.json", { cache: "no-store" });
    if (!r.ok) return null;
    return ((await r.json()) as { version?: string }).version ?? null;
  } catch {
    return null; // offline, or no version.json (dev, other hosting)
  }
}

async function check() {
  if (import.meta.env.DEV || updateReady() || document.visibilityState !== "visible") return;
  const v = await liveVersion();
  if (v && v !== __APP_VERSION__) setUpdateReady(true);
}

/** A lazy chunk is gone: learn whether a newer build is live (the boundary shows a skeleton meanwhile). */
async function onChunkError() {
  // Already known: no need to ask again (a failed preload retries on every hover).
  if (import.meta.env.DEV || state() !== "idle" || updateReady()) return;
  setState("checking");
  const v = await liveVersion();
  if (v && v !== __APP_VERSION__) setUpdateReady(true);
  setState("idle");
}

/** Called once from main.tsx, before render. */
export function startDeployWatch() {
  // Vite fires this when a lazy chunk (JS or CSS) is gone. No preventDefault: with it the import
  // resolves to undefined and lazy() throws a TypeError; without it the real error reaches RouteBoundary.
  addEventListener("vite:preloadError", () => void onChunkError());
  addEventListener("online", () => setOnline(true));
  addEventListener("offline", () => setOnline(false));
  queryClient.getMutationCache().subscribe(() => setSaves(queryClient.isMutating()));
  document.addEventListener("visibilitychange", () => void check());
  setInterval(() => void check(), POLL_MS);
}
