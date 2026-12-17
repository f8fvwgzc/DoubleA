import type { JSX } from "solid-js";
import { Bot, CalendarRange, CircleDashed, Flag, Tag, UserRound } from "lucide-solid";
import { useIterations, useLabels, useTeamLabels, useTeamMembers } from "~/api/queries/workspace";
import { PRIORITIES, priorityLabel, STATUSES, statusLabel, type Iteration } from "~/api/types";
import { t } from "~/i18n";
import { iterationName, openIterations } from "~/lib/iterations";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { Avatar } from "../common/Avatar";
import { PriorityIcon } from "../issue/PriorityIcon";
import { StatusIcon } from "../issue/StatusIcon";
import type { FieldKey } from "./ops";

export type FilterOption = { value: string; label: string; hint?: string; icon?: () => JSX.Element };
export type FilterField = {
  key: FieldKey;
  label: () => string;
  icon: () => JSX.Element;
  /** Options in the order the menu shows them (and chips list values). */
  options: () => FilterOption[];
  state: () => "loading" | "error" | "ready";
  retry?: () => void;
  /** Shown when there are no options. */
  empty: () => string;
};

type Q = { isError: boolean; isLoading: boolean; refetch: () => unknown };
const stateOf = (q: Q) => (q.isError ? "error" : q.isLoading ? "loading" : "ready");
const dot = (color: string) => () => (
  <span aria-hidden="true" class="size-2 shrink-0 rounded-full" style={{ "background-color": color }} />
);
/** Current and planned periods first (by start), then past ones (latest first). */
const iterationOrder = (list: Iteration[]) => {
  const open = openIterations(list);
  const past = list
    .filter((i) => !open.includes(i))
    .toSorted((a, b) => b.starts_on.localeCompare(a.starts_on));
  return [...open, ...past];
};

/**
 * The six filter fields and where their options come from: fixed statuses and priorities, the team's
 * members (else the workspace's; agents only when agentic), the team's labels (else the workspace's),
 * the project's milestones and the team's iterations.
 */
export function useFilterFields(
  teamId: () => string | undefined,
  milestones: () => { id: string; name: string }[] | undefined,
): FilterField[] {
  const s = useSession();
  const l = useLookup();
  const members = useTeamMembers(teamId);
  const teamLabels = useTeamLabels(teamId);
  const wsLabels = useLabels(() => (teamId() ? undefined : s.wsId()));
  const iterations = useIterations(teamId);
  const labelsQ = () => (teamId() ? teamLabels : wsLabels);
  const people = () =>
    (teamId() ? (members.data ?? []) : l.members())
      .map((m) => m.user)
      .filter((u) => u.kind !== "agent" || s.agentic());
  return [
    {
      key: "status",
      label: () => t("filters.field.status"),
      icon: () => <CircleDashed />,
      options: () =>
        STATUSES.map((st) => ({ value: st, label: statusLabel(st), icon: () => <StatusIcon status={st} /> })),
      state: () => "ready",
      empty: () => "",
    },
    {
      key: "priority",
      label: () => t("filters.field.priority"),
      icon: () => <PriorityIcon priority={2} class="size-4 shrink-0" />,
      options: () =>
        PRIORITIES.map((p) => ({
          value: String(p),
          label: priorityLabel(p),
          icon: () => <PriorityIcon priority={p} class="size-3.5 shrink-0 text-muted-foreground" />,
        })),
      state: () => "ready",
      empty: () => "",
    },
    {
      key: "assignee_ids",
      label: () => t("filters.field.assignee"),
      icon: () => <UserRound />,
      options: () =>
        people().map((u) => ({
          value: u.id,
          label: u.name,
          hint: u.kind === "agent" ? t("filters.agent") : undefined,
          icon: () =>
            u.kind === "agent" ? <Bot class="text-violet-500" /> : <Avatar name={u.name} size="xs" />,
        })),
      state: () => (teamId() ? stateOf(members) : "ready"),
      retry: () => void members.refetch(),
      empty: () => t("filters.empty.assignee"),
    },
    {
      key: "label_ids",
      label: () => t("filters.field.labels"),
      icon: () => <Tag />,
      options: () =>
        (labelsQ().data ?? []).map((lb) => ({ value: lb.id, label: lb.name, icon: dot(lb.color) })),
      state: () => stateOf(labelsQ()),
      retry: () => void labelsQ().refetch(),
      empty: () => t("filters.empty.labels"),
    },
    {
      key: "milestone_id",
      label: () => t("filters.field.milestone"),
      icon: () => <Flag />,
      options: () => (milestones() ?? []).map((m) => ({ value: m.id, label: m.name })),
      state: () => "ready",
      empty: () => t("filters.empty.milestone"),
    },
    {
      key: "iteration_id",
      label: () => t("filters.field.iteration"),
      icon: () => <CalendarRange />,
      options: () =>
        iterationOrder(teamId() ? (iterations.data ?? []) : []).map((it) => ({
          value: it.id,
          label: iterationName(it),
          hint: it.state === "current" ? t("filters.current") : undefined,
        })),
      state: () => (teamId() ? stateOf(iterations) : "ready"),
      retry: () => void iterations.refetch(),
      empty: () => t("filters.empty.iteration"),
    },
  ];
}

/**
 * A chosen value's name: its option, else a person known to the workspace (an agent only when agentic),
 * else "Unknown".
 */
export function useValueName() {
  const s = useSession();
  const l = useLookup();
  const person = (id: string) => {
    const u = l.user(id);
    return u && (u.kind !== "agent" || s.agentic()) ? u.name : undefined;
  };
  return (field: FilterField, value: string) =>
    field.options().find((o) => o.value === value)?.label ??
    (field.key === "assignee_ids" ? person(value) : undefined) ??
    t("filters.unknown");
}
