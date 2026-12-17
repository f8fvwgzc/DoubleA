import type { RunStatus } from "~/api/types";

/* Types of the run live view's log (log.ts builds it from the run stream). */

export type FileChange = { path: string; kind?: unknown; diff?: string | null };
/** The union of event payload fields we read (each event type sets a few of them). */
export type EventData = {
  text?: string; item_id?: string; call_id?: string; runner?: string; model?: string; effort?: string;
  branch?: string; summary?: string | string[]; queued?: boolean; command?: string; cwd?: string;
  status?: string; exit_code?: number | null; output?: string | null; changes?: FileChange[]; diff?: string;
  name?: string; arguments?: unknown; ok?: boolean; result?: unknown; approval_id?: string; kind?: string;
  itemId?: string; reason?: string; decision?: string; url?: string; title?: string; proposal_id?: string;
  key?: string; message?: string; error?: string | null; agent_key?: string;
}; // prettier-ignore
/** One frame of `GET /runs/{id}/stream` (services/oce-svc/docs/runs.md#events). */
export type RunEvent = { seq: number; type: string; data: EventData };
type StateData = Pick<EventData, "runner" | "model" | "effort" | "branch" | "name" | "reason">;
export type RunItem =
  | { t: "text"; key?: string; text: string; done: boolean }
  | { t: "user"; text: string; queued?: boolean }
  | {
      t: "command";
      key: string;
      command: string;
      cwd?: string;
      status: string;
      exit?: number | null;
      output: string;
    }
  | { t: "files"; key: string; status: string; changes: FileChange[] }
  | { t: "diff"; diff: string }
  | { t: "tool"; key: string; name: string; args?: unknown; ok?: boolean; result?: unknown; done: boolean }
  | {
      t: "approval";
      id: string;
      kind: string;
      itemId?: string;
      command?: string;
      cwd?: string;
      reason?: string;
      decision?: string;
    }
  | { t: "artifact"; kind: string; url?: string; title?: string }
  | { t: "proposal"; id: string; key: string; name: string }
  /** A run state change, worded by the view (`runs.log.*`) so it follows the UI language. */
  | ({ t: "state"; say: "queued" | "started" | "deploying" | "workspace" | "paused" | "resumed" } & StateData)
  | { t: "note"; text: string; tone?: "error" | "muted" }
  | { t: "finished"; status: RunStatus; error?: string | null };

/** Everything the live view shows, rebuilt from the event stream. `seq` is the last applied event id. */
export type RunLog = { seq: number; status: RunStatus | null; model?: string; items: RunItem[] };
