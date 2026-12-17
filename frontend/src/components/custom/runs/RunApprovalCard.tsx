import { For, Show } from "solid-js";
import { Hand } from "lucide-solid";
import type { ApprovalIn } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import type { RunItem } from "~/lib/runs/log";

type Item = Extract<RunItem, { t: "approval" }>;
const DECIDED: Record<string, () => string> = {
  accept: () => t("runs.decision.accept"),
  acceptForSession: () => t("runs.decision.acceptForSession"),
  decline: () => t("runs.decision.decline"),
  cancel: () => t("runs.decision.cancel"),
};

/**
 * The sandbox asks before a command or a file change (Codex approval policy). Unanswered requests time
 * out as declined on the server, so the card only needs the two answers.
 */
export function RunApprovalCard(props: {
  it: Item;
  files?: string[];
  canAnswer: boolean;
  busy: boolean;
  onAnswer: (decision: ApprovalIn["decision"]) => void;
}) {
  const title = () =>
    props.it.kind === "file_change" ? t("runs.approval.files") : t("runs.approval.command");
  return (
    <div class="rounded-lg border border-amber-500/40 bg-amber-500/5 p-3 text-sm">
      <p class="flex items-center gap-2 font-medium">
        <Hand class="size-4 text-amber-600 dark:text-amber-500" />
        {title()}
      </p>
      <Show when={props.it.command}>
        <pre class="mt-2 overflow-x-auto rounded-md bg-background px-2 py-1.5 font-mono text-xs">
          {props.it.command}
        </pre>
      </Show>
      <Show when={props.files?.length}>
        <ul class="mt-2 font-mono text-xs">
          <For each={props.files}>{(f) => <li>{f}</li>}</For>
        </ul>
      </Show>
      <Show when={props.it.cwd}>
        <p class="mt-1 font-mono text-xs text-muted-foreground">{t("runs.trace.cwd", props.it.cwd!)}</p>
      </Show>
      <Show when={props.it.reason}>
        <p class="mt-2 text-muted-foreground">{props.it.reason}</p>
      </Show>
      <Show
        when={!props.it.decision}
        fallback={
          <p class="mt-2 text-xs text-muted-foreground">
            {DECIDED[props.it.decision!]?.() ?? props.it.decision}
          </p>
        }
      >
        <Show
          when={props.canAnswer}
          fallback={<p class="mt-2 text-xs text-muted-foreground">{t("runs.approval.waiting")}</p>}
        >
          <div class="mt-3 flex gap-2">
            <Button size="sm" disabled={props.busy} onClick={() => props.onAnswer("accept")}>
              {t("runs.approval.accept")}
            </Button>
            <Button
              size="sm"
              variant="outline"
              disabled={props.busy}
              onClick={() => props.onAnswer("decline")}
            >
              {t("runs.approval.decline")}
            </Button>
          </div>
        </Show>
      </Show>
    </div>
  );
}
