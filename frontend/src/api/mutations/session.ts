import { clearCache } from "~/lib/persist";
import { exclusive, logoutPending, setSession, signOut } from "~/stores/auth";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import type { LoginOut, RoleOption, TokenOut } from "../types";

/** Login step 1. A user with several login roles gets a selection token and picks one (R12). */
export const login = (email: string, password: string): Promise<LoginOut> =>
  ok(sdk.login({ body: { provider: "local", email, password } }));

/** Microsoft sign-in (R60): the one-time ticket from `/auth/callback?t=` gives the same answer as login. */
export const redeemEntra = (ticket: string): Promise<LoginOut> => ok(sdk.entraRedeem({ body: { ticket } }));

/** Every new token starts from an empty cache, so one role never sees another role's data. */
export async function applyToken(t: TokenOut) {
  await clearCache();
  await setSession(t.access_token);
}

export async function selectRole(selectionToken: string, opt: RoleOption) {
  const body = { selection_token: selectionToken, role: opt.role, workspace_id: opt.workspace_id ?? null };
  await applyToken(await ok(sdk.selectRole({ body })));
}

/** Under the session lock: no tab renews (or gives up on) the old token while the server swaps it. */
export const switchRole = (opt: RoleOption) =>
  exclusive(async () => applyToken(await ok(sdk.switchRole({ body: opt }))));

/**
 * Ends the session on the server (revokes the token and the refresh cookie), then in every tab. Until the
 * server confirms, the next page load revokes the cookie instead of restoring the session from it.
 */
export const logout = () =>
  exclusive(async () => {
    logoutPending(true);
    await sdk.logout().then(
      () => logoutPending(false),
      () => undefined,
    );
    await signOut();
  });
