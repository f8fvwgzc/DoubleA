import { For, Show } from "solid-js";
import type { Run } from "~/api/types";
import { t } from "~/i18n";
import { useRunDrawer } from "~/lib/runs/drawer";
import { ago, cn } from "~/lib/utils";
import { runKindLabel, runStatusLabel, RunStatusIcon } from "./RunStatus";

const summary = (r: Run) =>
  (r.error || r.output || r.input.message || r.input.title || "").split("\n").find((l) => l.trim()) ?? "";

/** Runs, newest first, as "#12" (R79). A row opens the live view drawer (`?run=12`). */
export function RunList(props: { runs: Run[]; showIssue?: boolean; limit?: number }) {
  const d = useRunDrawer();
  return (
    <ul class="flex flex-col">
      <For each={props.runs.slice(0, props.limit ?? 50)}>
        {(r) => (
          <li>
            <button
              onClick={() => d.open(r)}
              aria-current={d.number() === r.number ? "true" : undefined}
              class={cn(
                "flex w-full items-center gap-2 rounded px-1.5 py-1.5 text-left text-sm hover:bg-accent/50",
                d.number() === r.number && "bg-accent/60",
              )}
            >
              <RunStatusIcon status={r.status} />
              <span class="shrink-0 text-xs text-muted-foreground tabular-nums">
                <span class="sr-only">{t("runs.list.run")} </span>#{r.number}
              </span>
              <span class="shrink-0 font-medium">{r.agent_key}</span>
              <span class="shrink-0 text-xs text-muted-foreground">{runKindLabel(r.kind)}</span>
              <Show when={props.showIssue && r.trigger.issue_identifier}>
                <span class="shrink-0 text-xs text-muted-foreground">{r.trigger.issue_identifier}</span>
              </Show>
              <span
                class={cn(
                  "min-w-0 flex-1 truncate text-xs",
                  r.error ? "text-destructive" : "text-muted-foreground",
                )}
              >
                {summary(r)}
              </span>
              <span class="sr-only">{runStatusLabel(r.status)}</span>
              <time class="shrink-0 text-xs text-muted-foreground tabular-nums" datetime={r.created_at}>
                {ago(r.created_at)}
              </time>
            </button>
          </li>
        )}
      </For>
    </ul>
  );
}
