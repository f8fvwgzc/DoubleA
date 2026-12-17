import { t } from "~/i18n";
import type * as G from "./gen/types.gen";

/** Every generated OpenAPI schema by its own name (`LoginOut`, `TaskCreate`, …), plus short names. */
export type * from "./gen/types.gen";
export type Issue = G.IssueOut;
export type Task = G.TaskOut;
export type Attachment = G.AttachmentOut;
export type Team = G.TeamOut;
export type Project = G.ProjectOut;
export type Member = G.MemberOut;
export type Label = G.LabelOut;
export type IterationSettings = G.IterationSettingsOut;
export type Comment = G.CommentOut;
export type Notification = G.NotificationOut;
export type Me = G.MeOut;
export type IssuePatch = G.IssueUpdate;
export type Repository = G.RepositoryOut;
export type OrgSettings = G.SettingsOut;
export type Agent = G.AgentOut;
export type Iteration = G.IterationOut;
type Status = G.Status;

/** Workflow order on every board and list (R85). Issues always start in Backlog. */
export const STATUSES: Status[] = ["Backlog", "Ready", "InProgress", "Waiting", "Hold", "Done", "Canceled"];
export const PRIORITIES = [1, 2, 3, 4, 0] as const;
const PRIORITY_KEY = ["none", "urgent", "high", "medium", "low"] as const;
const ROLES = ["platform_admin", "workspace_admin", "member", "guest"] as const;
const PROJECT_STATUSES = ["backlog", "planned", "in_progress", "paused", "completed", "canceled"] as const;

/* Display labels follow the UI language (R62). Call them in JSX or an accessor so they re-render. */
export const statusLabel = (s: Status) => t(`issues.status.${s}`);
export const priorityLabel = (p: number) => t(`issues.priority.${PRIORITY_KEY[p] ?? "none"}`);
export const roleLabel = (r: string) =>
  (ROLES as readonly string[]).includes(r) ? t(`issues.role.${r as (typeof ROLES)[number]}`) : r;
export const projectStatusLabel = (s: string) =>
  (PROJECT_STATUSES as readonly string[]).includes(s)
    ? t(`issues.projectStatus.${s as (typeof PROJECT_STATUSES)[number]}`)
    : s;

/** Map whose values are translated on every read, so `STATUS_LABEL[s]` in JSX follows the language. */
function translated<K extends PropertyKey>(keys: readonly K[], label: (k: K) => string): Record<K, string> {
  const map = {} as Record<K, string>;
  for (const k of keys) Object.defineProperty(map, k, { enumerable: true, get: () => label(k) });
  return Object.freeze(map);
}
export const STATUS_LABEL = translated(STATUSES, statusLabel);
export const PRIORITY_LABEL: Record<number, string> = translated(PRIORITIES, priorityLabel);
export const ROLE_LABEL: Record<string, string> = translated(ROLES, roleLabel);

const TSHIRT: Record<number, string> = {
  0: "0",
  1: "XS",
  2: "S",
  3: "M",
  5: "L",
  8: "XL",
  13: "XXL",
  21: "XXXL",
};
export const estimateLabel = (team: Team | undefined, v: number | null | undefined) =>
  v == null ? "" : team?.estimate_type === "tshirt" ? (TSHIRT[v] ?? String(v)) : String(v);

/** Active work, the way Linear's "Active" tab shows it. Hold is open but parked, so not active. */
export const isActive = (s: Status) => s === "Ready" || s === "InProgress" || s === "Waiting";
export const isClosed = (s: Status) => s === "Done" || s === "Canceled";

/* Agent runs (oce-svc, relayed by work-svc; services/oce-svc/docs/runs.md). The routes return plain
 * dicts, so these shapes are ours. */
export type RunStatus = "queued" | "running" | "waiting" | "paused" | "succeeded" | "failed" | "canceled";
export const RUN_ACTIVE: readonly RunStatus[] = ["queued", "running", "waiting", "paused"];
export type RunApproval = {
  id: string;
  kind: "command" | "file_change";
  request: Record<string, unknown>;
  status: "pending" | "decided" | "expired";
  decision: string | null;
};
export type Run = {
  /** Internal key: API paths only, never shown (R79). */
  id: string;
  /** Public "Run #12", per workspace: what people see and what `?run=` holds. */
  number: number;
  agent_key: string;
  kind: "chat" | "propose" | "plan" | "code";
  status: RunStatus;
  trigger: {
    by?: string;
    issue_id?: string;
    issue_identifier?: string;
    task_id?: string;
    repository_id?: string;
  };
  input: { message?: string; title?: string };
  runner: string;
  model: string | null;
  effort: string | null;
  output: string;
  result: Record<string, unknown>;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  approvals?: RunApproval[];
};
/** 202 answer of `POST /runs` and `POST /tasks/{id}/execute`. */
export type RunStarted = {
  run_id: string;
  number: number;
  status: RunStatus;
  runner: string;
  stream: string;
};
/** An agent designed by an agent run (R32, parked under R89). `body` is the rendered profile. */
export type AgentProposal = {
  id: string;
  run_id: string | null;
  proposed_by: string;
  key: string;
  name: string;
  description: string;
  body: string;
  skills: string[];
  harness_key: string;
  team_ids: string[];
  status: "pending" | "accepted" | "rejected";
  created_at: string;
};
