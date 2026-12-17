import { createQuery, useQueryClient, type QueryClient } from "@tanstack/solid-query";
import { ok } from "~/api/client";
import * as sdk from "~/api/gen/sdk.gen";
import { keys } from "~/api/keys";
import type { ModelChoice } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { chatKeys } from "./keys";

/** Reasoning effort of a model (R59), in the order the menus list them. */
export type Effort = ModelChoice["efforts"][number];
export const EFFORTS: readonly Effort[] = ["none", "minimal", "low", "medium", "high", "xhigh", "max"];

export const isEffort = (e: string | null | undefined): e is Effort =>
  !!e && (EFFORTS as readonly string[]).includes(e);

/** "high" -> the translated label; an effort the app does not know stays as it is. */
export const effortLabel = (e: string) => (isEffort(e) ? t(`org.models.effort.${e}`) : e);

export type ChatModels = {
  /** The models the workspace enabled for agents; empty while loading or when the caller may not see them. */
  models: () => ModelChoice[];
  /** The workspace's default model (R59), when one is set. */
  defaultModel: () => string | null;
  find: (id: string | null | undefined) => ModelChoice | undefined;
};

/** The third part of keys.orgSettings(ws): Organization settings, OpenAI's included. */
const ORG_SETTINGS = keys.orgSettings("")[2];
const watched = new WeakSet<QueryClient>();

/**
 * Saving OpenAI settings on /organization (key, base URL, enabled models, default) changes what a chat may
 * pick. The save writes the org-settings query (setQueryData) or invalidates it (clear, a realtime
 * `settings` change), so either one refreshes every workspace's model list. One listener per client.
 */
function followSettings(qc: QueryClient) {
  if (watched.has(qc)) return;
  watched.add(qc);
  const off = qc.getQueryCache().subscribe((e) => {
    const k = e.query.queryKey;
    if (e.type !== "updated" || k[0] !== "ws" || k[2] !== ORG_SETTINGS) return;
    if (e.action.type === "invalidate" || (e.action.type === "success" && e.action.manual))
      void qc.invalidateQueries({ queryKey: chatKeys.models(String(k[1])) });
  });
  import.meta.hot?.dispose(off);
}

/**
 * The models a chat may pick, with their reasoning efforts: GET /agentic/models (R82), for every member who
 * may use agents; an empty list when the workspace has no OpenAI key. A composer mounts on each chat switch:
 * the client's short staleTime keeps that from refetching each time, and a settings save refreshes it.
 */
export function useChatModels(ws: () => string | null | undefined): ChatModels {
  const s = useSession();
  followSettings(useQueryClient());
  const q = createQuery(() => ({
    queryKey: chatKeys.models(ws() ?? ""),
    queryFn: () => ok(sdk.listChatModels()),
    enabled: !!ws() && s.agentic() && s.can("agent.use"),
  }));
  // A failed refetch keeps the last list (status "error" with data): the picker stays as it was.
  const models = () => (q.isPending ? [] : (q.data?.models ?? []));
  return {
    models,
    defaultModel: () => (q.isPending ? null : (q.data?.default_model ?? null)),
    find: (id) => (id ? models().find((m) => m.id === id) : undefined),
  };
}
