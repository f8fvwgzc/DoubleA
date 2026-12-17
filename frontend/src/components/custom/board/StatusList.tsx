import { createMemo, createSignal, createUniqueId, For } from "solid-js";
import type { Issue, Status } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import type { NewIssueDefaults } from "../issue/NewIssueDialog";
import { BOARD_STATUSES, groupByStatus } from "./columns";
import { StatusGroup } from "./StatusGroup";
import { useDropMonitor } from "./useDropMonitor";

/**
 * Linear-style list (R85): one group per status, always all seven in workflow order, rows in the board's
 * manual order. Groups fold; empty ones stay as short headers. Rows drag between places and groups
 * like board cards; the status picker on each row is the keyboard way.
 */
export function StatusList(props: { issues: Issue[]; defaults?: NewIssueDefaults }) {
  const s = useSession();
  const scope = createUniqueId();
  const hint = createUniqueId();
  const groups = createMemo(() => groupByStatus(props.issues));
  const [closed, setClosed] = createSignal<ReadonlySet<Status>>(new Set());
  const toggle = (st: Status) =>
    setClosed((c) => {
      const next = new Set(c);
      if (!next.delete(st)) next.add(st);
      return next;
    });
  useDropMonitor(scope, groups);
  return (
    <section aria-label={t("board.list")} aria-describedby={hint} class="flex flex-col">
      <p id={hint} class="sr-only">
        {s.readOnly() ? t("board.readOnlyHint") : t("board.dragHint")}
      </p>
      <For each={BOARD_STATUSES}>
        {(status) => (
          <StatusGroup
            status={status}
            issues={groups()[status]}
            scope={scope}
            canDrag={!s.readOnly()}
            open={!closed().has(status)}
            onToggle={() => toggle(status)}
            defaults={props.defaults}
          />
        )}
      </For>
    </section>
  );
}
