import { createSignal, For, Show } from "solid-js";
import { ChevronDown, Plus } from "lucide-solid";
import { STATUSES, statusLabel, type Issue, type Status } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { IssueRow } from "./IssueRow";
import { openNewIssue, type NewIssueDefaults } from "./NewIssueDialog";
import { StatusIcon } from "./StatusIcon";

/** Sort like Linear inside a group: priority (urgent first, none last), then newest update. */
export const byPriority = (a: Issue, b: Issue) =>
  (a.priority || 9) - (b.priority || 9) || b.updated_at.localeCompare(a.updated_at);

/** Issues grouped by status, with counts. Only Backlog has a quick "+": every issue starts there (R85). */
export function IssueList(props: { issues: Issue[]; defaults?: NewIssueDefaults }) {
  const s = useSession();
  const [closed, setClosed] = createSignal<Set<Status>>(new Set());
  const toggle = (st: Status) =>
    setClosed((c) => {
      const n = new Set(c);
      if (n.has(st)) n.delete(st);
      else n.add(st);
      return n;
    });
  const group = (st: Status) => props.issues.filter((i) => i.status === st).toSorted(byPriority);
  return (
    <div class="flex flex-col">
      <For each={STATUSES}>
        {(st) => (
          <Show when={group(st).length > 0}>
            <div class="flex h-9 items-center gap-2 border-b bg-muted/40 px-4 text-sm">
              <button
                class="flex items-center gap-2"
                onClick={() => toggle(st)}
                aria-expanded={!closed().has(st)}
              >
                <ChevronDown class={cn("size-3.5 transition-transform", closed().has(st) && "-rotate-90")} />
                <StatusIcon status={st} />
                <span class="font-medium">{statusLabel(st)}</span>
                <span class="text-muted-foreground tabular-nums">{group(st).length}</span>
              </button>
              <Show when={st === "Backlog" && !s.readOnly()}>
                <button
                  class="ml-auto rounded p-1 text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
                  aria-label={t("issues.list.newIn", statusLabel(st))}
                  title={t("issues.list.newIn", statusLabel(st))}
                  onClick={() => openNewIssue(props.defaults)}
                >
                  <Plus class="size-3.5" />
                </button>
              </Show>
            </div>
            <Show when={!closed().has(st)}>
              <For each={group(st)}>{(issue) => <IssueRow issue={issue} />}</For>
            </Show>
          </Show>
        )}
      </For>
    </div>
  );
}
