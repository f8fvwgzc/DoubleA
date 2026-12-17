import { Show } from "solid-js";
import { Bot, UserRound } from "lucide-solid";
import { useUpdateIssue } from "~/api/mutations/issues";
import {
  estimateLabel,
  PRIORITIES,
  priorityLabel,
  STATUSES,
  statusLabel,
  type Issue,
  type Status,
} from "~/api/types";
import { t } from "~/i18n";
import { useLookup } from "~/lib/lookup";
import { Avatar } from "../common/Avatar";
import { PickerMenu } from "../common/PickerMenu";
import { PriorityIcon } from "./PriorityIcon";
import { StatusIcon } from "./StatusIcon";

/** Linear-style property menus. Every pick is an optimistic update (rolls back if Cedar says no). */
type Props = { issue: Issue; showLabel?: boolean; disabled?: boolean };

/** `onPick` runs before the update, with the new status (boards use it to move focus with the card). */
export function StatusMenu(props: Props & { onPick?: (status: Status) => void }) {
  const update = useUpdateIssue();
  return (
    <PickerMenu
      label={t("issues.menu.status")}
      valueLabel={statusLabel(props.issue.status)}
      value={props.issue.status}
      disabled={props.disabled}
      options={STATUSES.map((s) => ({ value: s, label: statusLabel(s), icon: <StatusIcon status={s} /> }))}
      onPick={(status) => {
        if (status !== props.issue.status) props.onPick?.(status);
        update.mutate({ id: props.issue.id, patch: { status } });
      }}
      trigger={
        <>
          <StatusIcon status={props.issue.status} />
          <Show when={props.showLabel}>
            <span class="text-sm">{statusLabel(props.issue.status)}</span>
          </Show>
        </>
      }
    />
  );
}

export function PriorityMenu(props: Props) {
  const update = useUpdateIssue();
  return (
    <PickerMenu
      label={t("issues.menu.priority")}
      valueLabel={priorityLabel(props.issue.priority)}
      value={props.issue.priority}
      disabled={props.disabled}
      options={PRIORITIES.map((p) => ({
        value: p,
        label: priorityLabel(p),
        icon: <PriorityIcon priority={p} />,
      }))}
      onPick={(priority) => update.mutate({ id: props.issue.id, patch: { priority } })}
      trigger={
        <>
          <PriorityIcon priority={props.issue.priority} class="size-3.5 shrink-0 text-muted-foreground" />
          <Show when={props.showLabel}>
            <span class="text-sm">{priorityLabel(props.issue.priority)}</span>
          </Show>
        </>
      }
    />
  );
}

/** Assignee can be a person or an agent: agents are workspace members too (R23). */
export function AssigneeMenu(props: Props) {
  const update = useUpdateIssue();
  const l = useLookup();
  const who = () => l.user(props.issue.assignee_id);
  const options = () => [
    {
      value: null as string | null,
      label: t("issues.menu.noAssignee"),
      icon: <UserRound class="text-muted-foreground" />,
    },
    ...l.members().map((m) => ({
      value: m.user.id as string | null,
      label: m.user.name,
      hint: m.user.kind === "agent" ? t("issues.menu.agent") : undefined,
      icon: m.user.kind === "agent" ? <Bot /> : <Avatar name={m.user.name} size="xs" />,
    })),
  ];
  return (
    <PickerMenu
      label={t("issues.menu.assignee")}
      valueLabel={who()?.name ?? t("issues.menu.unassigned")}
      value={props.issue.assignee_id}
      disabled={props.disabled}
      options={options()}
      onPick={(assignee_id) => update.mutate({ id: props.issue.id, patch: { assignee_id } })}
      trigger={
        <Show
          when={who()}
          fallback={
            <UserRound class="size-4 text-muted-foreground/60" aria-label={t("issues.menu.unassigned")} />
          }
        >
          {(u) => (
            <>
              <Show when={u().kind === "agent"} fallback={<Avatar name={u().name} size="xs" />}>
                <Bot class="size-4 text-violet-500" />
              </Show>
              <Show when={props.showLabel}>
                <span class="text-sm">{u().name}</span>
              </Show>
            </>
          )}
        </Show>
      }
    />
  );
}

export function EstimateMenu(props: Props) {
  const update = useUpdateIssue();
  const l = useLookup();
  const team = () => l.team(props.issue.team_id);
  const options = () => [
    { value: null as number | null, label: t("issues.menu.noEstimate") },
    ...(team()?.estimate_options ?? []).map((v) => ({
      value: v as number | null,
      label: estimateLabel(team(), v),
    })),
  ];
  return (
    <Show when={(team()?.estimate_options.length ?? 0) > 0}>
      <PickerMenu
        label={t("issues.menu.estimate")}
        valueLabel={estimateLabel(team(), props.issue.estimate) || t("issues.menu.noEstimate")}
        value={props.issue.estimate}
        disabled={props.disabled}
        options={options()}
        onPick={(estimate) => update.mutate({ id: props.issue.id, patch: { estimate } })}
        trigger={
          <span class="text-xs text-muted-foreground tabular-nums">
            {estimateLabel(team(), props.issue.estimate) ||
              (props.showLabel ? t("issues.menu.noEstimate") : "–")}
          </span>
        }
      />
    </Show>
  );
}
