import { Show } from "solid-js";
import { useRuns } from "~/api/queries/runs";
import { RUN_ACTIVE } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { RunList } from "./RunList";

/** Agent runs on one issue (issue page, inside <Agentic>). Hidden until the issue has a run. */
export function IssueRuns(props: { issueId: string }) {
  const s = useSession();
  // Guests may not use agents (Cedar): their runs query would only answer 403.
  return (
    <Show when={s.can("agent.use")}>
      <IssueRunList issueId={props.issueId} />
    </Show>
  );
}

function IssueRunList(props: { issueId: string }) {
  const s = useSession();
  const runs = useRuns(s.wsId, () => props.issueId);
  const active = () => runs.data?.filter((r) => RUN_ACTIVE.includes(r.status)).length ?? 0;
  return (
    <Show when={runs.isSuccess && runs.data.length}>
      <section class="flex flex-col gap-1" aria-label={t("runs.list.heading")}>
        <h3 class="text-sm font-medium">
          {t("runs.list.heading")}{" "}
          <Show when={active()}>
            <span class="text-muted-foreground tabular-nums">{t("runs.list.active", active())}</span>
          </Show>
        </h3>
        <RunList runs={runs.data!} limit={10} />
      </section>
    </Show>
  );
}
