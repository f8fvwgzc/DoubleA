import { createStore } from "zustand/vanilla";
import { clearCache } from "~/lib/persist";
import { deadline, LOGOUT_KEY, lock, ls, post, TOKEN_KEY, tokenOf, who, whoami, type Mode } from "./auth-io";
import { select } from "./solid";

export { claims, CSRF_HEADER } from "./auth-io";

/**
 * Session (R64). The access token lives in memory only; the refresh token is an HttpOnly, first-party
 * cookie that work-svc sets (Safari-safe: same origin via the /api proxy, never readable by script).
 * One refresh, role switch or logout at a time per browser (Web Locks); tabs kept in step with
 * BroadcastChannel, where the latest state wins.
 *
 * Mode: "cookie" once a refresh call worked; "legacy" when work-svc has no POST /auth/refresh: known at build
 * time when its OpenAPI lacks the route (`__AUTH_REFRESH__`, then nothing probes it), else when it answers
 * 404/405; "unknown" until we know, and again after each sign-out, so a backend upgrade or rollback is
 * noticed at the next sign-in. Outside "cookie" the token is also kept in localStorage.
 */
export type AuthStatus = "booting" | "anon" | "authed";
type AuthState = { token: string | null; exp: number; status: AuthStatus; mode: Mode };
/** A tab's new session for the others: `exp` in local time, `at` orders states (old builds send neither). */
type Msg = { t: "token" | "logout"; token?: string | null; mode?: Mode; exp?: number; at?: number };
type Opts = { mode?: Mode; exp?: number; at?: number; tell?: boolean };

const blank: AuthState = { token: null, exp: 0, status: "booting", mode: "unknown" };
export const authStore = createStore<AuthState>()(() => blank);
export const token = select(authStore, (s) => s.token);
export const authStatus = select(authStore, (s) => s.status);
export const identity = select(authStore, (s) => who(s.token));

const bc = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel("doublea-auth");
let timer: ReturnType<typeof setTimeout> | undefined;
let inflight: Promise<string | null> | null = null;
/** When this tab's session state was set: a message older than it is dropped; a change ends a wait. */
let stamp = 0;
/** This tab holds the lock in `exclusive`: requests must not renew then (the lock is not re-entrant). */
let held = false;

function apply(t: string | null, o: Opts = {}) {
  const mode = t ? (o.mode ?? authStore.getState().mode) : "unknown";
  stamp = o.at ?? Math.max(Date.now(), stamp + 1);
  const exp = t ? (o.exp ?? deadline(t)) : 0;
  ls(TOKEN_KEY, mode === "cookie" ? null : t);
  authStore.setState({ token: t, exp, status: t ? "authed" : "anon", mode });
  schedule();
  const msg: Msg = { t: t ? "token" : "logout", token: t, mode, exp, at: stamp };
  // oxlint-disable-next-line unicorn/require-post-message-target-origin -- BroadcastChannel has no targetOrigin
  if (o.tell !== false) bc?.postMessage(msg);
}

const current = () => authStore.getState().token;
/** Apply `t` if `valid()` still holds after another user's or role's cache was dropped. */
async function adopt(t: string | null, valid: () => boolean, o: Opts): Promise<boolean> {
  if (!valid()) return false;
  if (who(t) !== who(current())) await clearCache();
  if (!valid()) return false;
  apply(t, o);
  return true;
}

/**
 * A new session (login, role pick, role switch). The caller clears the cache first. Outside cookie
 * mode, one refresh call finds out whether work-svc keeps sessions in a cookie.
 */
export async function setSession(accessToken: string) {
  ls(LOGOUT_KEY, null); // this sign-in replaced the cookie an unconfirmed logout left behind
  apply(accessToken, __AUTH_REFRESH__ ? {} : { mode: "legacy" });
  if (authStore.getState().mode === "cookie" || !__AUTH_REFRESH__) return;
  const s0 = stamp;
  try {
    const res = await post("refresh", accessToken);
    const t = res.ok ? await tokenOf(res) : null;
    if (stamp !== s0) return; // signed out or replaced meanwhile
    if (t) apply(t, { mode: "cookie" });
    else if (res.status === 404 || res.status === 405) apply(accessToken, { mode: "legacy" });
  } catch {
    /* offline: stays unknown, token kept in localStorage */
  }
}

/** Drop the session here and in every tab, with all cached data. */
export async function signOut() {
  await clearCache();
  apply(null);
}

bc?.addEventListener("message", (e: MessageEvent<Msg>) => {
  const { t, mode, exp, at = Date.now() } = e.data;
  const next = t === "token" ? (e.data.token ?? null) : null;
  void adopt(next, () => at >= stamp, { mode, exp, at, tell: false });
});

/** Run `fn` (role switch, logout) with no renewal in any tab meanwhile. `fn` must not await refresh(). */
export async function exclusive<T>(fn: () => Promise<T>): Promise<T> {
  await ensureFresh(); // renew before taking the lock
  return lock(async () => {
    held = true;
    try {
      return await fn();
    } finally {
      held = false;
    }
  });
}

/** Marks a logout the server has not confirmed yet (see LOGOUT_KEY). */
export const logoutPending = (on: boolean) => void ls(LOGOUT_KEY, on ? "1" : null);

/**
 * New access token after `stale` failed. Concurrent callers share one call; a token another tab already
 * renewed (or, outside cookie mode, saved) is reused. Only a rejected session signs out (401/403; in cookie
 * mode also a missing route): offline or 5xx throws and keeps the session for a later try.
 */
export function refresh(stale: string | null = current()): Promise<string | null> {
  inflight ??= lock(async () => {
    const s = authStore.getState();
    const s0 = stamp;
    const same = () => stamp === s0;
    if (!s.token) return null;
    if (s.token !== stale && s.exp - Date.now() > 30_000) return s.token;
    const cookie = s.mode === "cookie";
    const disk = cookie ? null : ls(TOKEN_KEY); // a newer session from another tab (login, role switch)
    if (disk && disk !== stale) return (await adopt(disk, same, { tell: false })) ? disk : current();
    // No refresh route (build flag): /auth/me says whether the bearer still works (the probe's 404 did before).
    const check = !cookie && !__AUTH_REFRESH__;
    const res = check ? await whoami(s.token) : await post("refresh", cookie ? null : s.token);
    const t = res.ok && !check ? await tokenOf(res) : null;
    if (!same()) return current(); // signed out, or a newer session arrived meanwhile
    if (t) return (await adopt(t, same, { mode: "cookie" })) ? t : current();
    // No refresh route, and the bearer still works: that 401 was about something else.
    if (!cookie && ((check && res.ok) || res.status === 404 || res.status === 405)) {
      authStore.setState({ mode: "legacy" });
      return s.token;
    }
    if ([401, 403, 404, 405].includes(res.status)) {
      await clearCache(); // the session is over, unless a newer one arrives meanwhile
      if (same()) apply(null);
      return current();
    }
    throw new Error(`refresh failed (${res.status})`);
  }).finally(() => (inflight = null));
  return inflight;
}

/** The token to send now; renews first when it expires within 30 s. */
export function ensureFresh(): Promise<string | null> {
  const s = authStore.getState();
  if (!held && s.mode === "cookie" && s.token && s.exp - Date.now() < 30_000)
    return refresh(s.token).catch(() => s.token);
  return Promise.resolve(s.token);
}

/** Renew about a minute before expiry (jittered, never sooner than 5 s, so tabs and users don't spin). */
function schedule() {
  clearTimeout(timer);
  const s = authStore.getState();
  if (s.mode !== "cookie" || !s.exp) return;
  const wait = Math.max(5_000, s.exp - Date.now() - 60_000 - Math.random() * 10_000);
  timer = setTimeout(() => void refresh(s.token).catch(() => setTimeout(schedule, 15_000)), wait);
}
// Background tabs get their timers throttled (Safari suspends them): check again when shown.
document.addEventListener("visibilitychange", () => {
  const s = authStore.getState();
  if (document.visibilityState === "visible" && s.mode === "cookie" && s.token && s.exp - Date.now() < 90_000)
    void refresh(s.token).catch(() => undefined);
});

const booting = () => authStore.getState().status === "booting";
/**
 * Restore the session on page load. Status stays "booting" (Root shows a splash) until it resolves or
 * another tab decides; offline it retries with backoff, or uses a saved legacy token at once.
 */
export async function bootAuth(attempt = 0): Promise<void> {
  if (ls(LOGOUT_KEY)) {
    // A logout the server never confirmed: end that session now instead of restoring it.
    const res = await lock(() => post("logout")).catch(() => null);
    if (res?.ok || res?.status === 401) logoutPending(false);
    return booting() ? apply(null, { tell: false }) : undefined;
  }
  const old = ls(TOKEN_KEY);
  if (!__AUTH_REFRESH__) return apply(old, { mode: "legacy", tell: false }); // bearer-only work-svc: no probe
  try {
    const res = await lock(() => post("refresh", old));
    const t = res.ok ? await tokenOf(res) : null;
    if (!booting()) return;
    if (t) return apply(t, { mode: "cookie", tell: false });
    if (res.status === 404 || res.status === 405) return apply(old, { mode: "legacy", tell: false });
    if (res.status === 401 || res.status === 403) return apply(null, { tell: false });
  } catch {
    /* offline */
  }
  if (!booting()) return;
  if (old) return apply(old, { tell: false });
  await new Promise((r) => setTimeout(r, Math.min(30_000, 1000 * 2 ** attempt)));
  return booting() ? bootAuth(attempt + 1) : undefined;
}
