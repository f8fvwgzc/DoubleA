import { Show } from "solid-js";
import { useRuns } from "~/api/queries/runs";
import { RunList } from "~/components/custom/runs/RunList";
import { Card, CardHeader, CardTitle } from "~/components/ui/card";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";

/** The workspace's latest runs (any agent); a row opens the live view. Hidden until there is one. */
export function AgentsRecentRuns() {
  const s = useSession();
  const runs = useRuns(s.wsId);
  return (
    <Show when={runs.isSuccess && runs.data.length > 0}>
      <section aria-labelledby="org-runs-title">
        <Card class="gap-2 py-4">
          <CardHeader class="px-4">
            <CardTitle>
              <h2 id="org-runs-title" class="text-sm">
                {t("agents.page.recentRuns")}
              </h2>
            </CardTitle>
          </CardHeader>
          <div class="px-2.5">
            <RunList runs={runs.data!} showIssue limit={20} />
          </div>
        </Card>
      </section>
    </Show>
  );
}
