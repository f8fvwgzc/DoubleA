import { Show } from "solid-js";
import { CalendarRange } from "lucide-solid";
import { useUpdateIssue } from "~/api/mutations/issues";
import { useIterations } from "~/api/queries/workspace";
import type { Issue } from "~/api/types";
import { t } from "~/i18n";
import { fmtSpan, iterationName, openIterations } from "~/lib/iterations";
import { PickerMenu } from "../common/PickerMenu";

const NONE = "none"; // a picker value can't be empty

/** The issue's iteration (R84): none, or a current or planned iteration of its own team. Optimistic. */
export function IterationMenu(props: { issue: Issue; disabled?: boolean }) {
  const update = useUpdateIssue();
  const list = useIterations(() => props.issue.team_id);
  const chosen = () => list.data?.find((i) => i.id === props.issue.iteration_id);
  const options = () => [
    { value: NONE, label: t("iterations.issue.none") },
    ...openIterations(list.data ?? []).map((i) => ({
      value: i.id,
      label: `${iterationName(i)} · ${fmtSpan(i.starts_on, i.ends_on)}`,
    })),
  ];
  const label = () => (chosen() ? iterationName(chosen()!) : t("iterations.issue.none"));
  return (
    <PickerMenu
      label={t("iterations.issue.label")}
      valueLabel={label()}
      value={props.issue.iteration_id ?? NONE}
      disabled={props.disabled}
      options={options()}
      onPick={(v) => update.mutate({ id: props.issue.id, patch: { iteration_id: v === NONE ? null : v } })}
      trigger={
        <>
          <CalendarRange class="size-4 text-muted-foreground" aria-hidden="true" />
          <span class="text-sm">{label()}</span>
          <Show when={chosen()?.state === "current"}>
            <span class="rounded-full border px-1.5 text-[10px] text-muted-foreground">
              {t("iterations.item.current")}
            </span>
          </Show>
        </>
      }
    />
  );
}
