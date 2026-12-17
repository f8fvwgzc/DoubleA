/** Plumbing for the session store (src/stores/auth.ts): claims, storage, the refresh lock, raw calls. */

export type Mode = "unknown" | "cookie" | "legacy";
type Claims = { sub?: string; role?: string; ws?: string | null; exp?: number; iat?: number };

export const TOKEN_KEY = "doublea.token";
/** Set until the server confirms a logout: the next boot revokes the refresh cookie instead of using it. */
export const LOGOUT_KEY = "doublea.logout";
/** Sent on every API call; work-svc requires it on cookie-auth endpoints (CSRF: forces same-origin). */
export const CSRF_HEADER = "X-DoubleA-CSRF";

/** JWT payload, unverified: only for timing and cache identity, never for access decisions. */
export function claims(t: string | null): Claims {
  try {
    const b = t!.split(".")[1]!.replace(/-/g, "+").replace(/_/g, "/");
    return JSON.parse(atob(b)) as Claims;
  } catch {
    return {};
  }
}

/** Who the cache belongs to: user + role + workspace. Changes on login, role switch or logout. */
export const who = (t: string | null) =>
  t ? [claims(t).sub, claims(t).role, claims(t).ws ?? ""].join("|") : "";

/**
 * Expiry in local time: the token's lifetime from now. A browser clock that is off then can't make every
 * token look expired (a refresh loop). Tokens arrive fresh; a saved legacy token's expiry is never used.
 */
export function deadline(t: string): number {
  const c = claims(t);
  return c.exp && c.iat ? Date.now() + (c.exp - c.iat) * 1000 : (c.exp ?? 0) * 1000;
}

/** localStorage: `ls(key)` reads, `ls(key, value)` writes (null removes). Blocked storage is ignored. */
export function ls(key: string, value?: string | null): string | null {
  try {
    if (value === undefined) return localStorage.getItem(key);
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    /* storage blocked: memory only */
  }
  return null;
}

/** One refresh, role switch or logout at a time in this browser (every tab). */
export const lock = <T>(fn: () => Promise<T>): Promise<T> =>
  navigator.locks ? navigator.locks.request("doublea-refresh", fn) : fn();

/** POST /auth/refresh or /auth/logout with the refresh cookie (and the bearer, when given). */
export function post(path: "refresh" | "logout", bearer?: string | null): Promise<Response> {
  const headers: Record<string, string> = { [CSRF_HEADER]: "1" };
  // Lets today's middleware route the call (it returns 401 for any unknown path without a token).
  if (bearer) headers.Authorization = `Bearer ${bearer}`;
  const init: RequestInit = { method: "POST", credentials: "same-origin", cache: "no-store", headers };
  return fetch(`/api/v1/auth/${path}`, init);
}

/** GET /auth/me with the bearer: whether that token still works, when work-svc has no refresh route to ask. */
export const whoami = (bearer: string): Promise<Response> =>
  fetch("/api/v1/auth/me", { headers: { Authorization: `Bearer ${bearer}` }, cache: "no-store" });

export const tokenOf = async (res: Response) => ((await res.json()) as { access_token: string }).access_token;
