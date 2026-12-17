import type { RunStatus } from "~/api/types";
import type { EventData, FileChange, RunEvent, RunItem, RunLog } from "./logTypes";

export type { EventData, FileChange, RunEvent, RunItem, RunLog } from "./logTypes";
export const emptyLog = (): RunLog => ({ seq: 0, status: null, items: [] });

const OUTPUT_CAP = 20_000;
const str = (v: unknown) => (v == null ? undefined : String(v));

/** Last item of type `t` with this key, so started → completed events update the same row. */
function find<T extends RunItem["t"]>(log: RunLog, t: T, key: unknown) {
  for (let i = log.items.length - 1; i >= 0; i--) {
    const it = log.items[i];
    if (it.t === t && "key" in it && it.key === key) return it as Extract<RunItem, { t: T }>;
  }
}

function closeText(log: RunLog) {
  for (const it of log.items) if (it.t === "text") it.done = true;
}

function text(log: RunLog, key: string | undefined, chunk: string, done: boolean) {
  const last = log.items[log.items.length - 1];
  const hit = key ? find(log, "text", key) : last?.t === "text" && !last.key && !last.done ? last : undefined;
  if (!hit) log.items.push({ t: "text", key, text: chunk, done });
  else if (done) Object.assign(hit, { text: chunk, done });
  else hit.text += chunk;
}

/**
 * Apply one event in place (works on a plain object and inside Solid's `produce`). Duplicates and
 * replays are dropped by `seq`, so a resumed stream can never show an event twice.
 */
export function applyEvent(log: RunLog, ev: RunEvent): void {
  if (ev.seq <= log.seq) return;
  log.seq = ev.seq;
  const d: EventData = ev.data ?? {};
  const key = str(d.item_id ?? d.call_id);
  switch (ev.type) {
    case "run.queued":
      log.status = "queued";
      return void log.items.push({ t: "state", say: "queued", runner: d.runner });
    case "run.started":
      log.status = "running";
      log.model = d.model;
      return void log.items.push({ t: "state", say: "started", model: d.model, effort: d.effort });
    case "agent.deploying": // OCE starts the run's agent, or waits for a free slot (R90)
      return void log.items.push({
        t: "state",
        say: "deploying",
        reason: d.reason,
        name: d.name || d.agent_key,
      });
    case "workspace.ready":
      return void log.items.push({ t: "state", say: "workspace", branch: d.branch });
    case "delta":
      return text(log, key, String(d.text ?? ""), false);
    case "message":
      return text(log, key, String(d.text ?? ""), true);
    case "turn.finished":
      return closeText(log);
    case "reasoning": {
      const s = Array.isArray(d.summary) ? d.summary.join(" ") : str(d.summary);
      return void (s && log.items.push({ t: "note", text: s, tone: "muted" }));
    }
    case "user.message":
      closeText(log);
      return void log.items.push({ t: "user", text: String(d.text ?? ""), queued: !!d.queued });
    case "command": {
      const hit = find(log, "command", key);
      const fields = {
        command: String(d.command ?? ""),
        cwd: str(d.cwd),
        status: String(d.status ?? ""),
        exit: d.exit_code,
      };
      if (!hit)
        return void log.items.push({
          t: "command",
          key: key ?? `c${ev.seq}`,
          output: d.output ?? "",
          ...fields,
        });
      Object.assign(hit, fields);
      if (d.output != null) hit.output = d.output;
      return;
    }
    case "command.output": {
      const hit = find(log, "command", key);
      if (hit) hit.output = (hit.output + String(d.text ?? "")).slice(-OUTPUT_CAP);
      return;
    }
    case "file_change": {
      const hit = find(log, "files", key);
      const fields = { status: String(d.status ?? ""), changes: (d.changes ?? []) as FileChange[] };
      return void (hit
        ? Object.assign(hit, fields)
        : log.items.push({ t: "files", key: key ?? `f${ev.seq}`, ...fields }));
    }
    case "diff": {
      const hit = log.items.find((i) => i.t === "diff");
      return void (hit
        ? Object.assign(hit, { diff: d.diff ?? "" })
        : log.items.push({ t: "diff", diff: d.diff ?? "" }));
    }
    case "tool.call":
    case "tool.result": {
      const done = ev.type === "tool.result";
      const hit = find(log, "tool", key);
      const fields = {
        name: String(d.name ?? "tool"),
        done,
        ...(done ? { ok: !!d.ok, result: d.result } : {}),
      };
      if (hit) return void Object.assign(hit, fields, d.arguments != null ? { args: d.arguments } : {});
      return void log.items.push({ t: "tool", key: key ?? `t${ev.seq}`, args: d.arguments, ...fields });
    }
    case "approval.needed":
      log.status = "waiting";
      return void log.items.push({ t: "approval", id: String(d.approval_id), kind: String(d.kind ?? "command"),
        itemId: str(d.itemId), command: str(d.command), cwd: str(d.cwd), reason: str(d.reason) }); // prettier-ignore
    case "approval.resolved": {
      const hit = log.items.find((i) => i.t === "approval" && i.id === d.approval_id);
      if (hit?.t === "approval") hit.decision = String(d.decision);
      if (log.status === "waiting") log.status = "running";
      return;
    }
    case "run.paused":
      log.status = "paused";
      return void log.items.push({ t: "state", say: "paused" });
    case "run.resumed":
      log.status = "running";
      return void log.items.push({ t: "state", say: "resumed" });
    case "artifact":
      return void log.items.push({
        t: "artifact",
        kind: String(d.kind ?? "file"),
        url: str(d.url),
        title: str(d.title ?? d.branch),
      });
    case "agent.proposed":
      return void log.items.push({
        t: "proposal",
        id: String(d.proposal_id),
        key: String(d.key),
        name: String(d.name),
      });
    case "error": // no message: the view says "Error"
      return void log.items.push({ t: "note", text: String(d.message ?? ""), tone: "error" });
    case "run.finished": {
      closeText(log);
      log.status = d.status as RunStatus;
      const said = log.items.some((i) => i.t === "text" && i.text.trim());
      if (!said && d.output) log.items.push({ t: "text", text: String(d.output), done: true });
      return void log.items.push({ t: "finished", status: d.status as RunStatus, error: d.error });
    }
  }
}
