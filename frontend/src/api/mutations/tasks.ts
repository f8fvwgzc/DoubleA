import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { tempId } from "../cache";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";
import type { Comment, Task, TaskCreate, TaskUpdate } from "../types";
import { failed, settle } from "./feedback";
import { notSavedYet } from "./issues";

/**
 * `onFailed` gets the refused task back (every failure) with the issue it was for, so the caller can put
 * the text back. The page may show another issue by the time the answer comes: hence the id.
 */
export function useCreateTask(
  issueId: () => string,
  onFailed?: (body: TaskCreate, forIssue: string) => void,
) {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationFn: async (body: TaskCreate) => {
      notSavedYet(issueId());
      return ok(sdk.createTask({ path: { issue_id: issueId() }, body }));
    },
    onMutate: () => ({ issueId: issueId() }),
    // Into its own issue's list. Realtime may have refetched that list with this task already in it.
    onSuccess: (task) =>
      qc.setQueryData<Task[]>(keys.tasks(task.issue_id), (l = []) =>
        l.some((x) => x.id === task.id) ? l : [...l, task],
      ),
    onError: (e, body, ctx) => {
      failed(t("sync.failed.taskCreate"), e);
      onFailed?.(body, ctx?.issueId ?? issueId());
    },
  }));
}

/** Optimistic task toggle / edit. */
export function useUpdateTask(issueId: () => string) {
  const qc = useQueryClient();
  return createMutation(() => ({
    mutationKey: ["tasks", issueId()],
    mutationFn: (v: { id: string; patch: TaskUpdate }) =>
      ok(sdk.updateTask({ path: { task_id: v.id }, body: v.patch })),
    onMutate: async (v) => {
      const group = ["tasks", issueId()] as const;
      const key = keys.tasks(issueId());
      await qc.cancelQueries({ queryKey: key });
      const before = qc.getQueryData<Task[]>(key)?.find((x) => x.id === v.id);
      qc.setQueryData<Task[]>(key, (l) =>
        l?.map((x) => (x.id === v.id ? ({ ...x, ...v.patch } as Task) : x)),
      );
      return { group, key, before };
    },
    onError: (e, _v, ctx) => {
      const before = ctx?.before;
      if (ctx && before)
        qc.setQueryData<Task[]>(ctx.key, (l) => l?.map((x) => (x.id === before.id ? before : x)));
      failed(t("sync.failed.taskUpdate"), e);
    },
    onSuccess: (task, _v, ctx) =>
      ctx && qc.setQueryData<Task[]>(ctx.key, (l) => l?.map((x) => (x.id === task.id ? task : x))),
    onSettled: (_d, _e, _v, ctx) => ctx && settle(qc, ctx.group, ctx.key),
  }));
}

/**
 * Optimistic comment: shows at once with a temp id, swapped for the server's on success.
 * `onFailed` gets the refused text back (every failure) with the issue it was for, so the caller can put
 * it in the box again, but only while that issue is still shown.
 */
export function useAddComment(issueId: () => string, onFailed?: (body: string, forIssue: string) => void) {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationKey: ["comments", issueId()],
    mutationFn: async (body: string) => {
      notSavedYet(issueId());
      return ok(sdk.addComment({ path: { issue_id: issueId() }, body: { body } }));
    },
    onMutate: async (body) => {
      const group = ["comments", issueId()] as const;
      const key = keys.comments(issueId());
      await qc.cancelQueries({ queryKey: key });
      const temp = {
        id: tempId(),
        issue_id: issueId(),
        parent_id: null,
        author_id: s.me()?.user.id ?? null,
        agent_id: null,
        body,
        created_at: new Date().toISOString(),
      } as Comment;
      qc.setQueryData<Comment[]>(key, (l = []) => [...l, temp]);
      return { group, key, tempId: temp.id, issueId: temp.issue_id };
    },
    onSuccess: (c, _b, ctx) =>
      ctx &&
      qc.setQueryData<Comment[]>(ctx.key, (l = []) => {
        const rest = l.filter((x) => x.id !== c.id); // realtime may have brought it already
        return rest.some((x) => x.id === ctx.tempId)
          ? rest.map((x) => (x.id === ctx.tempId ? c : x))
          : [...rest, c];
      }),
    onError: (e, body, ctx) => {
      if (ctx) qc.setQueryData<Comment[]>(ctx.key, (l) => l?.filter((x) => x.id !== ctx.tempId));
      failed(t("sync.failed.comment"), e);
      onFailed?.(body, ctx?.issueId ?? issueId());
    },
    onSettled: (_d, _e, _b, ctx) => ctx && settle(qc, ctx.group, ctx.key),
  }));
}
