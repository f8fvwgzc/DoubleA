import type { QueryClient, QueryKey } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { toast } from "~/stores/toast";
import { ApiError } from "../client";

/**
 * Why a call failed, in the UI language. Server details are shown only for 4xx answers that explain
 * the request (409, 422, …); network, auth and server errors get a fixed, translated line.
 */
export function reason(e: unknown): string {
  if (!(e instanceof ApiError)) return t("sync.error.unknown");
  const s = e.status;
  if (s === undefined) return navigator.onLine ? t("sync.error.network") : t("sync.error.offline");
  if (s === 401) return t("sync.error.session");
  if (s === 403) return t("sync.error.forbidden");
  if (s === 404) return t("sync.error.notFound");
  if (s >= 500) return t("sync.error.server");
  return e.message && e.message !== "Request failed" ? e.message : t("sync.error.unknown");
}

/**
 * oce-svc's own sentence in a 503 (R90: why OpenClaw Enterprise did not take an agent, e.g. "OpenClaw Enterprise
 * is still working on this workspace: the agent was not created"), else undefined. work-svc words an edit oce-svc
 * refused as "oce-svc: <sentence>" (the prefix is dropped), and a call that never reached oce-svc as "oce-svc
 * unreachable: <network error>": that one is not for people, so reason() gives the translated line instead.
 */
export function oceSentence(e: unknown): string | undefined {
  if (!(e instanceof ApiError) || e.status !== 503 || !e.message || e.message === "Request failed") return;
  if (e.message.startsWith("oce-svc unreachable")) return;
  return e.message.replace(/^oce-svc: /, "") || undefined;
}

/**
 * Error toast: what failed (title) and why (description). With `id`, a failure replaces the toast of the
 * same id instead of stacking (several writes refused at once, like one board drop, show one toast).
 */
export const failed = (title: string, e: unknown, id?: number) =>
  toast.error(title, id === undefined ? { description: reason(e) } : { description: reason(e), id });

/**
 * After an optimistic mutation: refetch `key` once the last mutation of `group` still running settles.
 * The server gets the final say, and an early refetch never overwrites a later optimistic change.
 * (In onSettled the settling mutation still counts as running, hence `<= 1`.)
 */
export function settle(qc: QueryClient, group: QueryKey, key: QueryKey) {
  if (qc.isMutating({ mutationKey: group }) <= 1) void qc.invalidateQueries({ queryKey: key });
}
