import { createEffect, createUniqueId, on, Show } from "solid-js";
import { createStore } from "solid-js/store";
import { useNavigate } from "@solidjs/router";
import { failed } from "~/api/mutations/feedback";
import { browserZone, useIterationWrites } from "~/api/mutations/iterations";
import { useIterationSettings } from "~/api/queries/workspace";
import type { IterationRollover } from "~/api/gen/types.gen";
import type { Team } from "~/api/types";
import { Switch } from "~/components/custom/affect/components/Switch";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { canManageTeam, todayIso } from "~/lib/iterations";
import { iterationsUrl } from "~/lib/links";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { FormField } from "../FormField";
import { CadencePreview } from "./CadencePreview";

const N = [1, 2, 3, 4, 5, 6, 7, 8];
const ROLLOVER: IterationRollover[] = ["review", "next", "backlog"];

/** Iterations (R84): the team's cadence, its preview, and a way to the iterations page. */
export function IterationsSection(props: { team: Team; onLeave: () => void }) {
  const s = useSession();
  const navigate = useNavigate();
  const saved = useIterationSettings(() => props.team.id);
  const w = useIterationWrites(() => props.team.id);
  const [draft, setDraft] = createStore({
    auto: false,
    weeks: 2,
    anchor: "" as string,
    ahead: 3,
    rollover: "review" as IterationRollover,
    timezone: "UTC",
  });
  const ids = {
    anchor: createUniqueId(),
    weeks: createUniqueId(),
    ahead: createUniqueId(),
    roll: createUniqueId(),
  };
  const allowed = () => canManageTeam(s, props.team);
  createEffect(
    on(
      () => saved.data,
      (d) => {
        if (!d) return;
        // Not set up yet: suggest today and this browser's zone (saving makes them the team's).
        setDraft({
          auto: d.auto ?? false,
          weeks: d.weeks ?? 2,
          anchor: d.anchor ?? todayIso(),
          ahead: d.ahead ?? 3,
          rollover: d.rollover ?? "review",
          timezone: d.configured ? (d.timezone ?? "UTC") : browserZone(),
        });
      },
    ),
  );
  const body = () => ({ ...draft, anchor: draft.anchor || null });

  const submit = async (e: Event) => {
    e.preventDefault();
    if (!allowed() || w.save.isPending) return;
    if (draft.auto && !draft.anchor) return void toast.error(t("iterations.cadence.needAnchor"));
    try {
      await w.save.mutateAsync(body());
      toast.success(t("iterations.cadence.saved"));
    } catch (err) {
      failed(t("iterations.cadence.failed"), err);
    }
  };
  const open = () => {
    props.onLeave();
    navigate(iterationsUrl(props.team.key));
  };

  return (
    <Show when={saved.data} fallback={<Skeleton class="h-64" />}>
      <form class="flex flex-col gap-5" onSubmit={submit} aria-busy={w.save.isPending}>
        <Switch
          placement="end"
          label={t("iterations.cadence.auto")}
          description={t("iterations.cadence.autoHint")}
          checked={draft.auto}
          disabled={!allowed()}
          onChange={(e) => setDraft("auto", e.currentTarget.checked)}
        />
        <div class="grid gap-4 sm:grid-cols-2">
          <FormField for={ids.weeks} errorId={`${ids.weeks}-e`} label={t("iterations.cadence.weeks")}>
            <Select
              aria-label={t("iterations.cadence.weeks")}
              options={N.map((n) => ({ value: n, label: t("iterations.cadence.week", n) }))}
              value={draft.weeks}
              onChange={(v) => setDraft("weeks", v)}
            />
          </FormField>
          <FormField
            for={ids.anchor}
            errorId={`${ids.anchor}-e`}
            label={t("iterations.cadence.anchor")}
            hint={t("iterations.cadence.anchorHint")}
          >
            <Input
              id={ids.anchor}
              type="date"
              disabled={!allowed()}
              value={draft.anchor}
              onInput={(e) => setDraft("anchor", e.currentTarget.value)}
            />
          </FormField>
          <FormField for={ids.ahead} errorId={`${ids.ahead}-e`} label={t("iterations.cadence.ahead")}>
            <Select
              aria-label={t("iterations.cadence.ahead")}
              options={N.map((n) => ({ value: n, label: t("iterations.cadence.aheadN", n) }))}
              value={draft.ahead}
              onChange={(v) => setDraft("ahead", v)}
            />
          </FormField>
          <FormField for={ids.roll} errorId={`${ids.roll}-e`} label={t("iterations.cadence.rollover")}>
            <Select
              aria-label={t("iterations.cadence.rollover")}
              options={ROLLOVER.map((r) => ({ value: r, label: t(`iterations.cadence.${r}`) }))}
              value={draft.rollover}
              onChange={(v) => setDraft("rollover", v)}
            />
          </FormField>
        </div>
        <p class="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
          {t("iterations.cadence.zone", draft.timezone)}
          <Show when={allowed() && draft.timezone !== browserZone()}>
            <button
              type="button"
              class="underline underline-offset-2"
              onClick={() => setDraft("timezone", browserZone())}
            >
              {t("iterations.cadence.useZone", browserZone())}
            </button>
          </Show>
        </p>
        <CadencePreview teamId={props.team.id} draft={body()} />
        <div class="flex items-center justify-between gap-2">
          <Button type="button" variant="ghost" onClick={open}>
            {t("iterations.cadence.viewList")}
          </Button>
          <Show when={allowed()}>
            <Button type="submit" disabled={w.save.isPending}>
              {w.save.isPending ? t("iterations.cadence.saving") : t("iterations.cadence.save")}
            </Button>
          </Show>
        </div>
      </form>
    </Show>
  );
}
