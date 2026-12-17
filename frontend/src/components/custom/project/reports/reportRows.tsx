import { Users } from "lucide-solid";
import { priorityLabel, statusLabel, type Issue } from "~/api/types";
import { Avatar } from "~/components/custom/common/Avatar";
import { PriorityIcon } from "~/components/custom/issue/PriorityIcon";
import { StatusIcon } from "~/components/custom/issue/StatusIcon";
import { t } from "~/i18n";
import type { useLookup } from "~/lib/lookup";
import type { BarRow } from "./BarList";
import { byAssignee, byPriority, byStatus } from "./stats";

/** All 7 statuses in board order (Backlog … Canceled), zeros included. */
export const statusRows = (issues: Issue[]): BarRow[] =>
  byStatus(issues).map(({ status, value }) => ({
    key: status,
    name: statusLabel(status),
    value,
    icon: () => <StatusIcon status={status} />,
  }));

/** Urgent, High, Medium, Low, No priority. */
export const priorityRows = (issues: Issue[]): BarRow[] =>
  byPriority(issues).map(({ priority, value }) => ({
    key: String(priority),
    name: priorityLabel(priority),
    value,
    icon: () => <PriorityIcon priority={priority} />,
  }));

/**
 * Top 8 people, then "N other people", then Unassigned. With `agentic` off (NON_AGENTIC=TRUE) agents are
 * hidden like everywhere else: their issues count as Unassigned, and no agent name is shown.
 */
export function assigneeRows(issues: Issue[], l: ReturnType<typeof useLookup>, agentic: boolean): BarRow[] {
  const isAgent = (id: string | null) => !!id && l.user(id)?.kind === "agent";
  const shown = agentic
    ? issues
    : issues.map((i) => (isAgent(i.assignee_id) ? { ...i, assignee_id: null } : i));
  return byAssignee(shown).map((r) => {
    if (r.kind === "user") {
      const name = l.user(r.id)?.name ?? "—";
      return { key: r.id, name, value: r.value, icon: () => <Avatar name={name} size="xs" /> };
    }
    const name =
      r.kind === "others" ? t("insights.reports.others", r.people) : t("insights.reports.unassigned");
    const icon = r.kind === "others" ? () => <Users class="size-4" /> : () => <Avatar size="xs" />;
    return { key: r.kind, name, value: r.value, icon };
  });
}
