import { createMemo, createSignal, createUniqueId, For } from "solid-js";
import type { Issue } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import type { NewIssueDefaults } from "../issue/NewIssueDialog";
import { BOARD_STATUSES, groupByStatus } from "./columns";
import { KanbanColumn } from "./KanbanColumn";
import { useAutoScroll } from "./useAutoScroll";
import { useDropMonitor } from "./useDropMonitor";

/**
 * Linear-style Kanban (R85): one column per status, always all seven. Drag a card to another column or
 * place (pragmatic-drag-and-drop); keyboard users move it with its status picker. Read-only sessions
 * see the board without dragging. `defaults` prefill the new-issue dialog of the Backlog "+".
 */
export function KanbanBoard(props: { issues: Issue[]; defaults?: NewIssueDefaults; class?: string }) {
  const s = useSession();
  const scope = createUniqueId();
  const hint = createUniqueId();
  const groups = createMemo(() => groupByStatus(props.issues));
  useDropMonitor(scope, groups);
  const [el, setEl] = createSignal<HTMLElement>();
  useAutoScroll(el, scope);
  return (
    <section
      ref={setEl}
      aria-label={t("board.kanban")}
      aria-describedby={hint}
      class={cn("flex h-full min-h-0 gap-2 overflow-x-auto p-3", props.class)}
    >
      <p id={hint} class="sr-only">
        {s.readOnly() ? t("board.readOnlyHint") : t("board.dragHint")}
      </p>
      <For each={BOARD_STATUSES}>
        {(status) => (
          <KanbanColumn
            status={status}
            issues={groups()[status]}
            scope={scope}
            canDrag={!s.readOnly()}
            defaults={props.defaults}
          />
        )}
      </For>
    </section>
  );
}
