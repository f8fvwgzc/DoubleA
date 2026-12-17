import { Show } from "solid-js";
import { createStore } from "solid-js/store";
import { Check, Hand } from "lucide-solid";
import { useRunActions } from "~/api/mutations/runs";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import type { PendingApproval } from "~/lib/chat/types";
import { useSession } from "~/lib/session";

type Decision = "accept" | "decline";

/** Answers given in this tab, by approval id: the card keeps its answer when the thread re-mounts. */
const [decided, setDecided] = createStore<Record<string, Decision>>({});

/**
 * The run waits on the person before a tool call (approval "ask", R82). Same route as the run drawer's
 * approval card (`POST /runs/{run}/approvals/{id}`); Cedar still decides on the server.
 */
export function ChatApproval(props: { approval: PendingApproval }) {
  const s = useSession();
  const actions = useRunActions(() => props.approval.run_id);
  const decision = () => decided[props.approval.approval_id];
  const busy = () => actions.approve.isPending || !!decision();
  const answer = (d: Decision) => {
    const id = props.approval.approval_id;
    actions.approve.mutate({ approvalId: id, decision: d }, { onSuccess: () => setDecided(id, d) });
  };
  return (
    <div class="rounded-lg border border-amber-500/40 bg-amber-500/5 p-3 text-sm">
      <p class="flex flex-wrap items-center gap-2 font-medium">
        <Hand aria-hidden="true" class="size-4 shrink-0 text-amber-600 dark:text-amber-500" />
        {t("thread.approval.title")}
        <code
          class="rounded bg-muted px-1.5 py-0.5 font-mono text-xs font-normal"
          title={t("thread.approval.tool", props.approval.tool)}
        >
          {props.approval.tool}
        </code>
      </p>
      <Show when={props.approval.summary}>
        <p class="mt-2 break-words whitespace-pre-wrap text-muted-foreground">{props.approval.summary}</p>
      </Show>
      <Show
        when={!s.readOnly()}
        fallback={<p class="mt-2 text-xs text-muted-foreground">{t("thread.approval.waiting")}</p>}
      >
        <div class="mt-3 flex items-center gap-2">
          <Button size="sm" class="transition-colors" disabled={busy()} onClick={() => answer("accept")}>
            {t("runs.approval.accept")}
          </Button>
          <Button
            size="sm"
            variant="outline"
            class="transition-colors"
            disabled={busy()}
            onClick={() => answer("decline")}
          >
            {t("runs.approval.decline")}
          </Button>
          <Show when={decision()}>
            {(d) => (
              <output class="ml-1 inline-flex items-center gap-1 text-xs text-muted-foreground">
                <Check aria-hidden="true" class="size-3.5" />
                {d() === "accept" ? t("runs.decision.accept") : t("runs.decision.decline")}
              </output>
            )}
          </Show>
        </div>
      </Show>
    </div>
  );
}
