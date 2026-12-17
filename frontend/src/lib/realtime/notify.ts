import type { QueryClient } from "@tanstack/solid-query";
import { keys } from "~/api/keys";
import { STATUSES, statusLabel, type Issue, type Member, type Notification, type Status } from "~/api/types";
import { t } from "~/i18n";

const isStatus = (s?: string): s is Status => STATUSES.includes(s as Status);

/**
 * A notification's headline in the UI language, rebuilt from its type (work-svc writes English titles:
 * "ENG-1 assigned to you", "ENG-1 moved to Done", "Ann commented on ENG-1"). Unknown types keep the title.
 */
export function notificationHeadline(n: Notification, ref?: string, actor?: string): string {
  if (!ref) return n.title;
  if (n.type === "assigned") return t("inbox.assigned", ref);
  if (n.type === "comment" && actor) return t("inbox.commented", actor, ref);
  const status = n.title.match(/ moved to (\w+)$/)?.[1];
  if (n.type === "status" && isStatus(status)) return t("inbox.moved", ref, statusLabel(status));
  return n.title;
}

/** The toast text of a live notification: issue key and actor name come from the workspace's cached lists. */
export function notificationToast(qc: QueryClient, ws: string, n: Notification): string {
  const ref = qc.getQueryData<Issue[]>(keys.issues(ws))?.find((i) => i.id === n.issue_id)?.identifier;
  const actor = qc.getQueryData<Member[]>(keys.members(ws))?.find((m) => m.user.id === n.actor_user_id);
  return notificationHeadline(n, ref, actor?.user.name);
}
