import { createMutation, useQueryClient, type QueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import type { IssueFilter, ViewIn, ViewOut } from "../gen/types.gen";
import { keys } from "../keys";
import { failed } from "./feedback";
import { withRow } from "./teams";

const LAYOUTS = ["list", "board"] as const;
const GROUPS = ["status", "priority", "assignee", "project", "milestone", "none"] as const;
const ORDERS = ["priority", "updated", "created", "estimate", "due_date"] as const;
const oneOf = <T extends string>(v: string, allowed: readonly T[], fallback: T): T =>
  allowed.includes(v as T) ? (v as T) : fallback;

/** The whole body for `PUT /views/{id}` (it replaces every field): the view as saved, `patch` on top. */
export const viewIn = (v: ViewOut, patch: Partial<ViewIn> = {}): ViewIn => ({
  name: v.name,
  description: v.description,
  team_id: v.team_id,
  project_id: v.project_id,
  filters: v.filters as IssueFilter, // stored by work-svc as a validated IssueFilter
  layout: oneOf(v.layout, LAYOUTS, "board"),
  group_by: oneOf(v.group_by, GROUPS, "status"),
  order_by: oneOf(v.order_by, ORDERS, "priority"),
  shared: v.shared,
  ...patch,
});

/** The cached row as the body will leave it (optimistic). */
const applied = (v: ViewOut, body: ViewIn): ViewOut => ({
  ...v,
  name: body.name,
  description: body.description ?? null,
  filters: { ...(body.filters ?? v.filters) },
  layout: body.layout ?? v.layout,
  group_by: body.group_by ?? v.group_by,
  order_by: body.order_by ?? v.order_by,
  shared: body.shared ?? v.shared,
});

const list = (qc: QueryClient, ws: string) => qc.getQueryData<ViewOut[]>(keys.views(ws));
const put = (qc: QueryClient, ws: string, fn: (l: ViewOut[]) => ViewOut[]) =>
  qc.setQueryData<ViewOut[]>(keys.views(ws), (l) => l && fn(l));

/** Save a new view (Cedar `view.create`). Not optimistic: the dialog waits for its id to open it. */
export function useCreateView() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (body: ViewIn) => ok(sdk.createView({ path: { ws_id: s.wsId()! }, body })),
    onSuccess: (view: ViewOut) => {
      qc.setQueryData<ViewOut[]>(keys.views(view.workspace_id), (l) => withRow(l, view));
      void qc.invalidateQueries({ queryKey: keys.views(view.workspace_id) });
    },
    onError: (e) => failed(t("views.failed.create"), e),
  }));
}

/**
 * Change a view: filters and layout ("Save"), name, description, sharing. The owner or a workspace admin
 * (the server checks). Optimistic; the row goes back as it was if the server refuses.
 */
export function useUpdateView() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (v: { id: string; body: ViewIn }) =>
      ok(sdk.updateView({ path: { view_id: v.id }, body: v.body })),
    onMutate: async (v) => {
      const ws = s.wsId() ?? "";
      await qc.cancelQueries({ queryKey: keys.views(ws) });
      const before = list(qc, ws)?.find((x) => x.id === v.id);
      put(qc, ws, (l) => l.map((x) => (x.id === v.id ? applied(x, v.body) : x)));
      return { ws, before };
    },
    onError: (e, _v, ctx) => {
      const before = ctx?.before;
      if (ctx && before) put(qc, ctx.ws, (l) => l.map((x) => (x.id === before.id ? before : x)));
      failed(t("views.failed.update"), e);
    },
    onSuccess: (view: ViewOut) =>
      qc.setQueryData<ViewOut[]>(keys.views(view.workspace_id), (l) => withRow(l, view)),
    onSettled: (_d, _e, _v, ctx) => ctx && void qc.invalidateQueries({ queryKey: keys.views(ctx.ws) }),
  }));
}

/** Delete a view (owner or workspace admin). Optimistic; it comes back at its place if refused. */
export function useDeleteView() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (id: string) => ok(sdk.deleteView({ path: { view_id: id } })),
    onMutate: async (id: string) => {
      const ws = s.wsId() ?? "";
      await qc.cancelQueries({ queryKey: keys.views(ws) });
      const rows = list(qc, ws) ?? [];
      const at = rows.findIndex((x) => x.id === id);
      put(qc, ws, (l) => l.filter((x) => x.id !== id));
      return { ws, at, before: at >= 0 ? rows[at] : undefined };
    },
    onError: (e, _id, ctx) => {
      const before = ctx?.before;
      if (ctx && before)
        put(qc, ctx.ws, (l) =>
          l.some((x) => x.id === before.id) ? l : [...l.slice(0, ctx.at), before, ...l.slice(ctx.at)],
        );
      failed(t("views.failed.delete"), e);
    },
    onSettled: (_d, _e, _id, ctx) => ctx && void qc.invalidateQueries({ queryKey: keys.views(ctx.ws) }),
  }));
}
