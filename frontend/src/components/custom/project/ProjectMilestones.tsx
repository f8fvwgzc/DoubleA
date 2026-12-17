import { createUniqueId, For, Show } from "solid-js";
import { Flag } from "lucide-solid";
import type { Issue, MilestoneOut } from "~/api/types";
import { Progress } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtDate } from "~/i18n/format";

/** Target dates are calendar days ("2026-12-31"): format them in UTC so no timezone shifts the day. */
export const day = (d: string) => fmtDate(d, { dateStyle: "medium", timeZone: "UTC" });

/** The project's milestones in plan order, each with its target date and done / total issues. */
export function ProjectMilestones(props: { milestones: MilestoneOut[]; issues: Issue[] }) {
  const id = createUniqueId();
  const sorted = () => props.milestones.toSorted((a, b) => a.sort_order - b.sort_order);
  const of = (m: MilestoneOut) => props.issues.filter((i) => i.milestone_id === m.id);
  const done = (m: MilestoneOut) => of(m).filter((i) => i.status === "Done").length;
  return (
    <section aria-labelledby={id} class="flex flex-col gap-3">
      <h2 id={id} class="text-sm font-medium">
        {t("issues.project.milestones")}
      </h2>
      <Show
        when={sorted().length > 0}
        fallback={<p class="text-sm text-muted-foreground">{t("project.overview.noMilestones")}</p>}
      >
        <ul class="flex flex-col divide-y rounded-lg border">
          <For each={sorted()}>
            {(m) => {
              const total = () => of(m).length;
              return (
                <li class="flex items-center gap-3 px-3 py-2 text-sm">
                  <Flag aria-hidden="true" class="size-3.5 shrink-0 text-muted-foreground" />
                  <span class="min-w-0 flex-1 truncate font-medium">{m.name}</span>
                  <Show when={m.target_date}>
                    {(d) => (
                      <time datetime={d()} class="shrink-0 text-xs text-muted-foreground">
                        {day(d())}
                      </time>
                    )}
                  </Show>
                  <span class="flex w-28 shrink-0 items-center gap-2">
                    <Progress value={total() ? done(m) / total() : 0} class="h-1" />
                    <span aria-hidden="true" class="text-xs text-muted-foreground tabular-nums">
                      {done(m)}/{total()}
                    </span>
                    <span class="sr-only">{t("project.overview.milestoneDone", done(m), total())}</span>
                  </span>
                </li>
              );
            }}
          </For>
        </ul>
      </Show>
    </section>
  );
}
