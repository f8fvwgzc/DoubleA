import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Notification } from "../types";
import { failed, settle } from "./feedback";

const GROUP = ["notifications"] as const;

/** Optimistic "read": the badge and the tab title drop at once, and come back if the server refuses. */
export function useMarkRead() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: GROUP,
    mutationFn: (id: string | "all"): Promise<unknown> =>
      id === "all"
        ? ok(sdk.readAll({ path: { ws_id: s.wsId()! } }))
        : ok(sdk.markRead({ path: { notification_id: id } })),
    onMutate: async (id) => {
      const key = keys.notifications(s.wsId()!);
      await qc.cancelQueries({ queryKey: key });
      const hit = (n: Notification) => !n.read_at && (id === "all" || n.id === id);
      const unread = new Set((qc.getQueryData<Notification[]>(key) ?? []).filter(hit).map((n) => n.id));
      const now = new Date().toISOString();
      qc.setQueryData<Notification[]>(key, (l) =>
        l?.map((n) => (unread.has(n.id) ? { ...n, read_at: now } : n)),
      );
      return { key, unread };
    },
    onError: (e, _id, ctx) => {
      if (ctx)
        qc.setQueryData<Notification[]>(ctx.key, (l) =>
          l?.map((n) => (ctx.unread.has(n.id) ? { ...n, read_at: null } : n)),
        );
      failed(t("sync.failed.markRead"), e);
    },
    onSettled: (_d, _e, _id, ctx) => ctx && settle(qc, GROUP, ctx.key),
  }));
}
