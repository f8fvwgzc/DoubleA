import { createMutation, useQueryClient, type QueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { insertIssue, isTemp, patchIssue, removeIssue, replaceIssue, tempId, upsertIssue } from "../cache";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Issue, IssueCreate, IssuePatch } from "../types";
import { failed, settle } from "./feedback";

/** Every write to the issue list shares this key: the list refetches once the last of them settles. */
const GROUP = ["issues"] as const;
/**
 * One toast for refused issue updates: a board drop can PATCH several issues (tied neighbours make room),
 * and offline or forbidden they would all fail at once. Negative, so it never meets a toast's own id.
 */
const UPDATE_FAILED_TOAST = -1;
const list = (qc: QueryClient, ws: string) => qc.getQueryData<Issue[]>(keys.issues(ws));

/** A row still being created has no server id: writes to it are refused here, not sent. */
export const notSavedYet = (id: string) => {
  if (isTemp(id)) throw new Error("This issue is still being created.");
};

/** Optimistic issue update: the UI changes now, rolls back if the server says no. */
export function useUpdateIssue() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: GROUP,
    mutationFn: async (v: { id: string; patch: IssuePatch }) => {
      notSavedYet(v.id);
      return ok(sdk.updateIssue({ path: { issue_id: v.id }, body: v.patch }));
    },
    onMutate: async (v) => {
      const ws = s.wsId()!;
      await qc.cancelQueries({ queryKey: keys.issues(ws) });
      const before = list(qc, ws)?.find((x) => x.id === v.id);
      const { label_ids: _ignored, ...patch } = v.patch;
      patchIssue(qc, ws, v.id, patch as Partial<Issue>);
      return { ws, before };
    },
    onError: (e, _v, ctx) => {
      // Roll back only a row still listed: a temp row swapped or a row deleted meanwhile stays gone.
      const before = ctx?.before;
      if (ctx && before)
        qc.setQueryData<Issue[]>(keys.issues(ctx.ws), (l) =>
          l?.map((x) => (x.id === before.id ? before : x)),
        );
      failed(t("sync.failed.issueUpdate"), e, UPDATE_FAILED_TOAST);
    },
    onSuccess: (issue, _v, ctx) => upsertIssue(qc, ctx?.ws ?? s.wsId()!, issue),
    onSettled: (_d, _e, _v, ctx) => ctx && settle(qc, GROUP, keys.issues(ctx.ws)),
  }));
}

/**
 * Optimistic create: a temp row shows at once (in Backlog, where every issue starts: R85; the body
 * carries no status) and is swapped for the real one. `onFailed` gets the
 * refused body back (every failure, not only the latest call's), so the caller can restore the draft.
 */
export function useCreateIssue(onFailed?: (body: IssueCreate, e: unknown) => void) {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: GROUP,
    mutationFn: (body: IssueCreate) => ok(sdk.createIssue({ body })),
    onMutate: async (body) => {
      const ws = s.wsId()!;
      await qc.cancelQueries({ queryKey: keys.issues(ws) });
      const id = tempId();
      const now = new Date().toISOString();
      const temp = {
        ...body,
        id,
        status: "Backlog",
        identifier: "…",
        number: 0,
        team_id: "",
        creator_id: s.me()?.user.id ?? "",
        labels: [],
        task_count: 0,
        task_done: 0,
        sort_order: 0, // what work-svc stores, so the row keeps its place when the real one replaces it
        completed_at: null,
        created_at: now,
        updated_at: now,
      } as unknown as Issue;
      upsertIssue(qc, ws, temp);
      return { ws, tempId: id };
    },
    onError: (e, body, ctx) => {
      if (ctx) removeIssue(qc, ctx.ws, ctx.tempId);
      failed(t("sync.failed.issueCreate"), e);
      onFailed?.(body, e);
    },
    onSuccess: (issue, _b, ctx) => {
      if (ctx) replaceIssue(qc, ctx.ws, ctx.tempId, issue);
      else upsertIssue(qc, s.wsId()!, issue);
      toast.success(t("sync.done.issueCreated", issue.identifier));
    },
    onSettled: (_d, _e, _b, ctx) => ctx && settle(qc, GROUP, keys.issues(ctx.ws)),
  }));
}

/** Optimistic delete: the row goes now and comes back at its place if the server refuses. */
export function useDeleteIssue() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: GROUP,
    mutationFn: (id: string) => ok(sdk.deleteIssue({ path: { issue_id: id } })),
    onMutate: async (id) => {
      const ws = s.wsId()!;
      await qc.cancelQueries({ queryKey: keys.issues(ws) });
      const rows = list(qc, ws) ?? [];
      const at = rows.findIndex((x) => x.id === id);
      removeIssue(qc, ws, id);
      return { ws, at, before: at >= 0 ? rows[at] : undefined };
    },
    onError: (e, _id, ctx) => {
      if (ctx?.before) insertIssue(qc, ctx.ws, ctx.before, ctx.at);
      failed(t("sync.failed.issueDelete"), e);
    },
    onSettled: (_d, _e, _id, ctx) => ctx && settle(qc, GROUP, keys.issues(ctx.ws)),
  }));
}
