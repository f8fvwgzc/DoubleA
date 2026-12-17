import { createQuery } from "@tanstack/solid-query";
import { isTemp } from "../cache";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

/**
 * Linear-style local-first: one query holds every open issue of the workspace.
 * Team, project and "my issues" pages filter it in memory, so navigation is instant.
 * The list is persisted to IndexedDB and kept fresh by realtime events.
 */
export const useIssues = (ws: () => string | null | undefined) =>
  createQuery(() => ({
    queryKey: keys.issues(ws() ?? ""),
    queryFn: () => ok(sdk.listWorkspaceIssues({ path: { ws_id: ws()! } })),
    enabled: !!ws(),
  }));

export const useTasks = (issue: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.tasks(issue() ?? ""),
    queryFn: () => ok(sdk.listTasks({ path: { issue_id: issue()! } })),
    enabled: !!issue() && !isTemp(issue()!),
  }));

/** Uploaded files of an issue and its tasks (R77). */
export const useAttachments = (issue: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.attachments(issue() ?? ""),
    queryFn: () => ok(sdk.listAttachments({ path: { issue_id: issue()! } })),
    enabled: !!issue() && !isTemp(issue()!),
  }));

export const useComments = (issue: () => string | undefined) =>
  createQuery(() => ({
    queryKey: keys.comments(issue() ?? ""),
    queryFn: () => ok(sdk.listComments({ path: { issue_id: issue()! } })),
    enabled: !!issue() && !isTemp(issue()!),
  }));
