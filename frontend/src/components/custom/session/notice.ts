import { createSignal } from "solid-js";
import { ApiError } from "~/api/client";
import { t } from "~/i18n";
import { authStore } from "~/stores/auth";
import { toast } from "~/stores/toast";

/**
 * A message for the sign-in card from another screen (the Microsoft callback). Cleared once signed in;
 * when the page load restores a session instead (no card then), it shows as a toast, never dropped.
 */
export type Notice = { kind: "info" | "error"; text: () => string };

export const [notice, setNotice] = createSignal<Notice | null>(null);
authStore.subscribe((s, prev) => {
  if (s.status !== "authed") return;
  const n = notice();
  if (n && prev.status === "booting") toast(n.text(), n.kind);
  setNotice(null);
});

const error = (text: () => string): Notice => ({ kind: "error", text });

/** work-svc's `?error=` after Microsoft: cancel (or refused there), failed, denied (no DoubleA user). */
export function entraNotice(code: string): Notice {
  if (code === "cancel") return { kind: "info", text: () => t("auth.entra.cancel") };
  if (code === "denied") return error(() => t("auth.entra.denied"));
  return error(() => t("auth.entra.failed"));
}

/** A ticket redeem that failed: expired or another browser (401), no role (403), or the network. */
export function redeemNotice(e: unknown): Notice {
  const status = e instanceof ApiError ? e.status : undefined;
  if (status === 401) return error(() => t("auth.entra.expired"));
  if (status === 403) return error(() => t("auth.errors.noRole"));
  if (status === 429) return error(() => t("auth.errors.rateLimited"));
  if (!status) return error(() => t("auth.errors.network"));
  if (status >= 500) return error(() => t("auth.errors.server"));
  return entraNotice("failed");
}
