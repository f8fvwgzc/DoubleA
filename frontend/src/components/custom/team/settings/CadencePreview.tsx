import { createEffect, createSignal, For, on, onCleanup, Show } from "solid-js";
import { previewIterations } from "~/api/mutations/iterations";
import type { IterationSettings, PlannedPeriod } from "~/api/gen/types.gen";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtSpan, iterationName } from "~/lib/iterations";

const badge = (p: PlannedPeriod) =>
  p.current ? t("iterations.cadence.current") : p.iteration_id ? undefined : t("iterations.cadence.created");

type Draft = Omit<IterationSettings, "configured" | "periods">;

/**
 * "Periods after change" (R84): what saving would give, from the server's own planner (nothing is saved).
 * Asks again 300 ms after the last edit; an older answer never replaces a newer one.
 */
export function CadencePreview(props: { teamId: string; draft: Draft }) {
  const [periods, setPeriods] = createSignal<PlannedPeriod[]>();
  const [busy, setBusy] = createSignal(false);
  let round = 0;
  createEffect(
    on(
      () => JSON.stringify(props.draft),
      () => {
        const mine = ++round;
        if (!props.draft.auto || !props.draft.anchor) return setPeriods([]);
        setBusy(true);
        const timer = setTimeout(() => {
          previewIterations(props.teamId, { ...props.draft })
            .then((r) => mine === round && setPeriods(r.periods ?? []))
            .catch(() => mine === round && setPeriods([]))
            .finally(() => mine === round && setBusy(false));
        }, 300);
        onCleanup(() => clearTimeout(timer));
      },
    ),
  );
  return (
    <section
      class="flex flex-col gap-2 rounded-md border bg-muted/30 p-3"
      aria-labelledby="cadence-preview-h"
    >
      <h3 id="cadence-preview-h" class="text-sm font-medium">
        {t("iterations.cadence.preview")}
      </h3>
      <Show
        when={periods()?.length}
        fallback={
          <Show
            when={busy()}
            fallback={<p class="text-sm text-muted-foreground">{t("iterations.cadence.previewNone")}</p>}
          >
            <Skeleton class="h-16" />
          </Show>
        }
      >
        <ol class="flex flex-col gap-1 text-sm" aria-busy={busy()}>
          <For each={periods()}>
            {(p) => (
              <li class="flex items-center gap-3">
                <span class="w-28 shrink-0 font-medium">
                  {iterationName({ name: null, number: p.number })}
                </span>
                <span class="text-muted-foreground tabular-nums">{fmtSpan(p.starts_on, p.ends_on)}</span>
                <Show when={badge(p)}>
                  <span class="rounded-full border px-2 py-px text-xs text-muted-foreground">{badge(p)}</span>
                </Show>
              </li>
            )}
          </For>
        </ol>
      </Show>
      <p class="text-xs text-muted-foreground">{t("iterations.cadence.keep")}</p>
    </section>
  );
}
