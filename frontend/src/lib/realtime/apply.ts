import type { QueryClient, QueryKey } from "@tanstack/solid-query";
import { removeIssue, upsertIssue } from "~/api/cache";
import { keys } from "~/api/keys";
import type { Issue, Notification } from "~/api/types";
import { toast } from "~/stores/toast";
import type { Invalidate } from "./batch";
import { chatsStale, emitAgentChat, type AgentChatFrame } from "~/lib/chat/events";
import { chatKeys } from "~/lib/chat/keys";
import { notificationToast } from "./notify";
import type { Frame } from "./transport";

/**
 * Tasks, comments or files of one issue. Catch-up frames carry no `data`, and their `changes` often no
 * issue_id (task, file and agent-comment rows): then every issue's lists (only the open ones refetch).
 */
const ofIssue = (key: (issue: string) => QueryKey, issue: unknown): QueryKey =>
  issue ? key(String(issue)) : ["issue"];

/**
 * Put one realtime frame into the query cache. Frames with `data` patch by id; others invalidate
 * through `inv` (batched per connection, see ./batch).
 */
export function applyFrame(qc: QueryClient, ws: string, f: Frame, inv: Invalidate) {
  if (f.type === "reset") {
    // Too far behind to catch up: everything of this workspace may be stale (the agent chat lists too).
    for (const k of [keys.ws(ws), ["issue"], ["team"], ["repo"], ["me"]]) inv(k);
    chatsStale(ws);
    return;
  }
  if (f.type === "notification" && f.data) {
    const n = f.data as unknown as Notification;
    // The user channel carries the user's notifications from every workspace: only this one's go here.
    if (n.workspace_id !== ws) return inv(keys.notifications(n.workspace_id));
    qc.setQueryData<Notification[]>(keys.notifications(ws), (l) =>
      !l || l.some((x) => x.id === n.id) ? l : [n, ...l],
    );
    toast.info(notificationToast(qc, ws, n));
    return;
  }
  // The person's agent chats (R82): lib/chat/sync.ts applies them while chats are on screen.
  if (f.type === "agent_chat") return emitAgentChat(ws, f as unknown as AgentChatFrame);
  if (f.type !== "sync") return;
  const changes = f.changes ?? {};
  const issueId = f.data?.issue_id ?? changes.issue_id;
  switch (f.entity) {
    case "issue":
      if (f.action === "deleted") removeIssue(qc, ws, f.id!);
      else if (f.data) upsertIssue(qc, ws, f.data as unknown as Issue);
      else inv(keys.issues(ws));
      if (changes.tasks_added) inv(keys.tasks(f.id!));
      break;
    case "task":
      inv(ofIssue(keys.tasks, issueId));
      inv(keys.issues(ws));
      break;
    case "attachment":
      inv(ofIssue(keys.attachments, issueId));
      break;
    case "comment":
      inv(ofIssue(keys.comments, issueId));
      break;
    case "project":
    case "milestone":
      inv(keys.projects(ws));
      break;
    case "team":
    case "team_member":
      inv(keys.teams(ws));
      inv(["me"]);
      if (f.entity === "team_member" && f.id) inv(keys.teamMembers(f.id)); // the team's Members list (R83)
      if (f.entity === "team" && f.id && "iterations_planned" in changes) {
        inv(keys.iterations(f.id)); // cadence saved or the sweep planned periods (R84)
        inv(keys.iterationSettings(f.id));
      }
      break;
    case "iteration": {
      const team = (f.data?.team_id ?? changes.team_id) as string | undefined;
      inv(team ? keys.iterations(team) : ["team"]);
      if (changes.issues_moved) inv(keys.issues(ws)); // closed or deleted: its issues moved
      break;
    }
    case "label": {
      inv(keys.labels(ws));
      const team = (f.data?.team_id ?? changes.team_id) as string | undefined;
      if (team) inv(keys.teamLabels(team));
      if (f.action !== "created") inv(keys.issues(ws)); // renamed, recolored or removed from issues
      break;
    }
    case "member":
      inv(keys.members(ws));
      break;
    case "repository":
      inv(keys.repos(ws));
      if (f.id) inv(keys.repoOverview(f.id));
      break;
    case "workspace":
      if (changes.settings) {
        inv(keys.orgSettings(ws));
        inv(chatKeys.models(ws)); // the OpenAI key or the enabled models (R59) may have changed
      }
      break;
  }
}
