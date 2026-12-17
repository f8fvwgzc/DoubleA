import { createMemo, createSignal, createUniqueId, For, Show } from "solid-js";
import type { Issue, Status } from "~/api/types";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import type { NewIssueDefaults } from "../issue/NewIssueDialog";
import { GroupHeading } from "./GroupHeading";
import { KanbanCard } from "./KanbanCard";
import { NewInBacklog } from "./NewInBacklog";
import { useAutoScroll } from "./useAutoScroll";
import { useDropGroup } from "./useDropGroup";

/** One status column: header (icon, name, count, "+" on Backlog), then its cards, scrolling on their own. */
export function KanbanColumn(props: {
  status: Status;
  issues: Issue[];
  scope: string;
  canDrag: boolean;
  defaults?: NewIssueDefaults;
}) {
  const s = useSession();
  const [el, setEl] = createSignal<HTMLElement>();
  const [list, setList] = createSignal<HTMLElement>();
  useAutoScroll(list, props.scope);
  // Keyed by id, not by object: a cache update keeps the card (and its drag registration) mounted.
  const ids = createMemo(() => props.issues.map((i) => i.id));
  const byId = createMemo(() => new Map(props.issues.map((i) => [i.id, i])));
  const drop = useDropGroup({ el, status: () => props.status, scope: props.scope });
  const endLine = () => drop.atEnd() && ids().at(-1) !== drop.source();
  const heading = createUniqueId();
  return (
    <section
      ref={setEl}
      aria-labelledby={heading}
      class={cn(
        "flex w-72 shrink-0 flex-col rounded-lg bg-muted/40 transition-colors",
        drop.over() && "bg-muted/70",
      )}
    >
      <header class="flex h-10 shrink-0 items-center gap-2 px-3 text-sm">
        <h2 id={heading} class="min-w-0">
          <GroupHeading status={props.status} count={props.issues.length} />
        </h2>
        <Show when={props.status === "Backlog" && !s.readOnly()}>
          <NewInBacklog defaults={props.defaults} class="ml-auto" />
        </Show>
      </header>
      {/* pt-2: room for the first card's top drop line, drawn in the gap above it (not clipped by the scroller). */}
      <ul ref={setList} class="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto px-1.5 pt-2 pb-2">
        <For each={ids()}>
          {(id, i) => (
            <Show when={byId().get(id)}>
              {(issue) => (
                <li>
                  <KanbanCard
                    issue={issue()}
                    scope={props.scope}
                    canDrag={props.canDrag}
                    prevId={ids()[i() - 1]}
                    nextId={ids()[i() + 1]}
                  />
                </li>
              )}
            </Show>
          )}
        </For>
        <Show when={endLine()}>
          <li aria-hidden="true" class="mx-0.5 h-0.5 shrink-0 rounded-full bg-primary" />
        </Show>
      </ul>
    </section>
  );
}
