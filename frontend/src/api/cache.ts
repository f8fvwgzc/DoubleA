import type { QueryClient } from "@tanstack/solid-query";
import { keys } from "./keys";
import type { Issue } from "./types";

/**
 * Small helpers that edit the cached workspace issue list by id. Used by mutations and realtime.
 * They only touch a list that is already loaded: returning undefined leaves the cache alone, so a
 * realtime frame never creates a partial list that would look fresh.
 */

/** Id of an optimistic row until the server answers. Queries skip "temp-…" ids. */
export const tempId = () =>
  `temp-${typeof crypto.randomUUID === "function" ? crypto.randomUUID() : `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`}`;
export const isTemp = (id: string) => id.startsWith("temp-");

/** `issue` replaces the row with its id, or goes first when it is new. */
function upserted(list: Issue[], issue: Issue): Issue[] {
  const i = list.findIndex((x) => x.id === issue.id);
  if (i < 0) return [issue, ...list];
  const copy = list.slice();
  copy[i] = issue;
  return copy;
}

export function upsertIssue(qc: QueryClient, ws: string, issue: Issue) {
  qc.setQueryData<Issue[]>(keys.issues(ws), (list) => list && upserted(list, issue));
}

export function patchIssue(qc: QueryClient, ws: string, id: string, patch: Partial<Issue>) {
  qc.setQueryData<Issue[]>(keys.issues(ws), (list) =>
    list?.map((x) => (x.id === id ? { ...x, ...patch, updated_at: new Date().toISOString() } : x)),
  );
}

export function removeIssue(qc: QueryClient, ws: string, id: string) {
  qc.setQueryData<Issue[]>(keys.issues(ws), (list) => list?.filter((x) => x.id !== id));
}

/** Put back a row removed optimistically, at its old position (no-op if it is there again). */
export function insertIssue(qc: QueryClient, ws: string, issue: Issue, at: number) {
  qc.setQueryData<Issue[]>(keys.issues(ws), (list) => {
    if (!list || list.some((x) => x.id === issue.id)) return list;
    const copy = list.slice();
    copy.splice(Math.max(0, Math.min(at, copy.length)), 0, issue);
    return copy;
  });
}

/**
 * Swap an optimistic row for the server's. Realtime may have delivered the real row first, and a
 * refetch may have dropped the temp row: either way the list ends with exactly one copy.
 */
export function replaceIssue(qc: QueryClient, ws: string, oldId: string, issue: Issue) {
  qc.setQueryData<Issue[]>(keys.issues(ws), (list) => {
    if (!list) return list;
    if (!list.some((x) => x.id === oldId)) return upserted(list, issue);
    return list.filter((x) => x.id !== issue.id).map((x) => (x.id === oldId ? issue : x));
  });
}

export const findIssue = (qc: QueryClient, ws: string, id: string) =>
  qc.getQueryData<Issue[]>(keys.issues(ws))?.find((x) => x.id === id || x.identifier === id);
