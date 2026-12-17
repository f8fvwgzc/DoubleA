import { CSRF_HEADER, ensureFresh, refresh, setSession, signOut, token } from "~/stores/auth";
import { client } from "./gen/client.gen";

/** The access token, reactive. The session itself lives in src/stores/auth.ts. */
export { token };

/** Compat for code written before src/stores/auth.ts: `setToken(null)` signs out. Prefer authFetch. */
export const setToken = (t: string | null) => void (t ? setSession(t) : signOut());

export class ApiError extends Error {
  constructor(
    message: string,
    public status?: number,
    /** Field → message, from a FastAPI 422 (`detail[].loc` like ["body", "title"]). */
    public fields: Record<string, string> = {},
    /** Machine-readable reason when work-svc sends one (`{ detail, code }`). */
    public code?: string,
  ) {
    super(message);
  }
}

type Detail = string | { msg?: string; loc?: (string | number)[] }[] | undefined;

/** FastAPI's `detail` (string, or a list of validation errors) as one readable line. */
function detailText(err: unknown): string {
  const d = (err as { detail?: Detail } | null)?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((x) => x.msg).join(", ");
  return err instanceof Error ? err.message : "Request failed";
}

function detailFields(err: unknown): Record<string, string> {
  const d = (err as { detail?: Detail } | null)?.detail;
  if (!Array.isArray(d)) return {};
  const out: Record<string, string> = {};
  for (const x of d) {
    const key = (x.loc ?? []).filter((p) => p !== "body").join(".");
    if (key && x.msg && !out[key]) out[key] = x.msg;
  }
  return out;
}

/**
 * Auth endpoints answer 401 for wrong credentials or an expired ticket: never refresh-and-retry those.
 * Role switch and logout run under the session lock (`exclusive`), where a refresh would deadlock.
 */
const NO_RETRY = /\/api\/v1\/auth\/(login|select-role|switch-role|refresh|logout|providers|entra\/redeem)$/;

/**
 * fetch with the session: bearer token (renewed first when about to expire), CSRF header, and on a 401
 * one refresh (shared by all callers) and one retry. The SDK uses it; so can raw streams (SSE, chat).
 */
export async function authFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const req = new Request(input, init);
  req.headers.set(CSRF_HEADER, "1");
  const used = await ensureFresh();
  if (used && !req.headers.has("authorization")) req.headers.set("Authorization", `Bearer ${used}`);
  const spare = req.clone(); // the body is consumed by fetch; keep a copy for the retry
  const res = await fetch(req);
  if (res.status !== 401 || !used || NO_RETRY.test(new URL(req.url).pathname)) return res;
  const fresh = await refresh(used).catch(() => null);
  if (!fresh || fresh === used) return res; // same token: it still works, the 401 was about something else
  spare.headers.set("Authorization", `Bearer ${fresh}`);
  return fetch(spare);
}

/*
 * The generated SDK (src/api/gen, `npm run api:generate`) calls this one client. It is generated with
 * throwOnError, so a failed call throws: the error interceptor turns it into an ApiError.
 */
client.setConfig({ fetch: authFetch });
client.interceptors.error.use((err, response) =>
  err instanceof ApiError
    ? err
    : new ApiError(
        detailText(err),
        response?.status,
        detailFields(err),
        (err as { code?: string } | null)?.code,
      ),
);

/** Body of a generated SDK call: `ok(sdk.listTeams({ path: { ws_id } }))`. */
export const ok = <T>(p: Promise<{ data: T }>): Promise<T> => p.then((r) => r.data);
