import { createMemo, For, Match, Switch } from "solid-js";
import { ChartNoAxesCombined } from "lucide-solid";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { LoadingBlock } from "~/components/custom/common/LoadingBlock";
import { useProjectCtx } from "~/components/custom/project/ProjectContext";
import { BarList } from "~/components/custom/project/reports/BarList";
import { ChartCard } from "~/components/custom/project/reports/ChartCard";
import { assigneeRows, priorityRows, statusRows } from "~/components/custom/project/reports/reportRows";
import { StatRow, StatTile } from "~/components/custom/project/reports/StatTile";
import { totals, weekly } from "~/components/custom/project/reports/stats";
import { SWATCH, WeeklyChart } from "~/components/custom/project/reports/WeeklyChart";
import { WeeklyTable } from "~/components/custom/project/reports/WeeklyTable";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";

/**
 * "/project/:id/reports" (R85): totals, issues by status / priority / assignee, and created vs completed per
 * week for the last 12 weeks. Hand-drawn bars (no chart library); every chart has a heading and a text twin.
 */
export default function ProjectReportsPage() {
  const ctx = useProjectCtx();
  const l = useLookup();
  const s = useSession();
  const sum = createMemo(() => totals(ctx.issues()));
  const weeks = createMemo(() => weekly(ctx.issues()));
  const created = () => weeks().reduce((n, w) => n + w.created, 0);
  const completed = () => weeks().reduce((n, w) => n + w.completed, 0);
  const status = createMemo(() => statusRows(ctx.issues()));
  const priority = createMemo(() => priorityRows(ctx.issues()));
  const people = createMemo(() => assigneeRows(ctx.issues(), l, s.agentic()));
  return (
    <Switch>
      <Match when={ctx.loading()}>
        <LoadingBlock class="flex flex-col gap-4 p-6">
          <Skeleton class="h-20" />
          <Skeleton class="h-64" />
        </LoadingBlock>
      </Match>
      <Match when={ctx.issues().length === 0}>
        <EmptyState
          icon={<ChartNoAxesCombined />}
          title={t("insights.reports.empty")}
          hint={t("insights.reports.emptyHint")}
        />
      </Match>
      <Match when={true}>
        <div class="flex flex-col gap-4 p-6">
          <StatRow>
            <StatTile label={t("insights.reports.total")} value={fmtNumber(sum().all)} />
            <StatTile label={t("insights.reports.open")} value={fmtNumber(sum().open)} />
            <StatTile label={t("insights.reports.done")} value={fmtNumber(sum().done)} />
            <StatTile
              label={t("insights.reports.completion")}
              value={fmtNumber(sum().completion, { style: "percent" })}
              hint={t("insights.reports.completionHint")}
            />
          </StatRow>
          <ChartCard
            title={t("insights.reports.weekly")}
            hint={t("insights.reports.weeklyHint", created(), completed())}
          >
            <ul class="flex gap-4 text-xs text-muted-foreground" aria-hidden="true">
              <For each={["created", "completed"] as const}>
                {(k) => (
                  <li class="flex items-center gap-1.5">
                    <span class={`size-2.5 rounded-[2px] ${SWATCH[k]}`} />
                    {t(`insights.reports.${k}`)}
                  </li>
                )}
              </For>
            </ul>
            <WeeklyChart weeks={weeks()} />
            <WeeklyTable weeks={weeks()} />
          </ChartCard>
          <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <ChartCard title={t("insights.reports.byStatus")}>
              <BarList rows={status()} total={sum().all} label={t("insights.reports.byStatus")} />
            </ChartCard>
            <ChartCard title={t("insights.reports.byPriority")}>
              <BarList rows={priority()} total={sum().all} label={t("insights.reports.byPriority")} />
            </ChartCard>
            <ChartCard title={t("insights.reports.byAssignee")} hint={t("insights.reports.byAssigneeHint")}>
              <BarList rows={people()} total={sum().all} label={t("insights.reports.byAssignee")} />
            </ChartCard>
          </div>
        </div>
      </Match>
    </Switch>
  );
}
