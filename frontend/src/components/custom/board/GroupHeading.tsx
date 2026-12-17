import { statusLabel, type Status } from "~/api/types";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { StatusIcon } from "../issue/StatusIcon";

/**
 * Status icon, name and count of a column or group. Screen readers hear one phrase ("Backlog, 3 issues")
 * instead of the icon's name, the name again and a bare number.
 */
export function GroupHeading(props: { status: Status; count: number; class?: string }) {
  return (
    <span class={cn("flex min-w-0 items-center gap-2", props.class)}>
      <span class="sr-only">{t("board.column", statusLabel(props.status), props.count)}</span>
      <span aria-hidden="true" class="contents">
        <StatusIcon status={props.status} />
        <span class="truncate font-medium">{statusLabel(props.status)}</span>
        <span class="text-muted-foreground tabular-nums">{props.count}</span>
      </span>
    </span>
  );
}
