import { Show } from "solid-js";
import { A } from "@solidjs/router";
import type { Issue } from "~/api/types";
import { Avatar } from "~/components/custom/common/Avatar";
import { StatusIcon } from "~/components/custom/issue/StatusIcon";
import { issueUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";

/**
 * Compact read-only issue row (the retrospective edits nothing, so no menus): status, identifier, title,
 * an optional note on the right (a date, "3 days late") and the assignee. The whole row links to the issue.
 */
export function RetroRow(props: { issue: Issue; note?: string; noteTitle?: string }) {
  const l = useLookup();
  const assignee = () => l.user(props.issue.assignee_id)?.name;
  return (
    <li>
      <A
        href={issueUrl(props.issue.identifier)}
        class="flex h-9 items-center gap-2 px-4 text-sm outline-none hover:bg-accent/50 focus-visible:bg-accent/50 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <StatusIcon status={props.issue.status} />
        <span class="w-16 shrink-0 text-xs text-muted-foreground tabular-nums">{props.issue.identifier}</span>
        <span class="min-w-0 flex-1 truncate">{props.issue.title}</span>
        <Show when={props.note}>
          <span class="shrink-0 text-xs text-muted-foreground tabular-nums" title={props.noteTitle}>
            {props.note}
          </span>
        </Show>
        <span class="flex shrink-0" title={assignee()}>
          <span aria-hidden="true" class="flex">
            <Avatar name={assignee()} size="xs" />
          </span>
          <Show when={assignee()}>
            <span class="sr-only">{assignee()}</span>
          </Show>
        </span>
      </A>
    </li>
  );
}
