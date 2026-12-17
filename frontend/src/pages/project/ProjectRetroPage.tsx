import { createMemo, For, Match, Switch } from "solid-js";
import { ClipboardList } from "lucide-solid";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { LoadingBlock } from "~/components/custom/common/LoadingBlock";
import { fmtDay, localYmd, daysBetween } from "~/components/custom/project/calendar/dates";
import { useProjectCtx } from "~/components/custom/project/ProjectContext";
import { retro } from "~/components/custom/project/retro/retro";
import { RetroMetrics } from "~/components/custom/project/retro/RetroMetrics";
import { RetroRow } from "~/components/custom/project/retro/RetroRow";
import { RetroGroup, RetroSection } from "~/components/custom/project/retro/RetroSection";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtDate, fmtDateTime } from "~/i18n/format";

const short = { month: "short", day: "numeric" } as const;

/**
 * "/project/:id/retrospective" (R85), read-only: metrics, then Completed (by week, newest first), Canceled,
 * Slipped (open and past due) and Wait / Hold. Rows link to their issues.
 */
export default function ProjectRetroPage() {
  const ctx = useProjectCtx();
  const today = localYmd();
  const data = createMemo(() => retro(ctx.issues(), today));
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
          icon={<ClipboardList />}
          title={t("insights.retro.empty")}
          hint={t("insights.retro.emptyHint")}
        />
      </Match>
      <Match when={true}>
        <div class="flex flex-col gap-6 pb-10">
          <div class="px-6 pt-6">
            <RetroMetrics data={data()} />
          </div>
          <RetroSection title={t("insights.retro.completed")} count={data().completed.length}>
            <For each={data().weeks}>
              {(w) => (
                <RetroGroup
                  title={t("insights.retro.weekOf", fmtDay(w.start, short))}
                  count={w.issues.length}
                >
                  <For each={w.issues}>
                    {(i) => (
                      <RetroRow
                        issue={i}
                        note={fmtDate(i.completed_at!, short)}
                        noteTitle={fmtDateTime(i.completed_at!)}
                      />
                    )}
                  </For>
                </RetroGroup>
              )}
            </For>
          </RetroSection>
          {/* canceled_at, never updated_at: that moves with every drag on the board. */}
          <RetroSection title={t("insights.retro.canceled")} count={data().canceled.length}>
            <ul>
              <For each={data().canceled}>
                {(i) => (
                  <RetroRow
                    issue={i}
                    note={i.canceled_at ? fmtDate(i.canceled_at, short) : undefined}
                    noteTitle={i.canceled_at ? fmtDateTime(i.canceled_at) : undefined}
                  />
                )}
              </For>
            </ul>
          </RetroSection>
          <RetroSection
            title={t("insights.retro.slipped")}
            count={data().slipped.length}
            hint={t("insights.retro.slippedHint")}
          >
            <ul>
              <For each={data().slipped}>
                {(i) => (
                  <RetroRow
                    issue={i}
                    note={t("insights.retro.late", daysBetween(i.due_date!, today))}
                    noteTitle={fmtDay(i.due_date!)}
                  />
                )}
              </For>
            </ul>
          </RetroSection>
          <RetroSection
            title={t("insights.retro.parked")}
            count={data().parked.length}
            hint={t("insights.retro.parkedHint")}
          >
            <ul>
              <For each={data().parked}>{(i) => <RetroRow issue={i} />}</For>
            </ul>
          </RetroSection>
        </div>
      </Match>
    </Switch>
  );
}
