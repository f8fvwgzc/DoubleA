import { createMemo, createSignal, createUniqueId, For, Show } from "solid-js";
import { ChevronRight } from "lucide-solid";
import type { Issue, Status } from "~/api/types";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import type { NewIssueDefaults } from "../issue/NewIssueDialog";
import { DropIndicator } from "./DropIndicator";
import { GroupHeading } from "./GroupHeading";
import { ListRow } from "./ListRow";
import { NewInBacklog } from "./NewInBacklog";
import { useDropGroup } from "./useDropGroup";

const toggleClass =
  "flex min-w-0 items-center gap-2 rounded outline-none focus-visible:ring-2 focus-visible:ring-ring/50";

/**
 * One status of the list: a sticky header (collapse toggle, count, "+" on Backlog) and its rows.
 * An empty group is a short header only, still a drop target, so a row can be dragged into it.
 */
export function StatusGroup(props: {
  status: Status;
  issues: Issue[];
  scope: string;
  canDrag: boolean;
  open: boolean;
  onToggle: () => void;
  defaults?: NewIssueDefaults;
}) {
  const s = useSession();
  const [el, setEl] = createSignal<HTMLElement>();
  const heading = createUniqueId();
  const rows = createUniqueId();
  const ids = createMemo(() => props.issues.map((i) => i.id));
  const byId = createMemo(() => new Map(props.issues.map((i) => [i.id, i])));
  const drop = useDropGroup({ el, status: () => props.status, scope: props.scope });
  const empty = () => props.issues.length === 0;
  const shown = () => props.open && !empty();
  const endLine = () => drop.atEnd() && ids().at(-1) !== drop.source();
  return (
    <section ref={setEl} aria-labelledby={heading} class={cn("relative", drop.over() && "bg-accent/30")}>
      <div class="sticky top-0 z-10 bg-background">
        <div class={cn("flex items-center gap-2 border-b bg-muted/40 px-4 text-sm", empty() ? "h-8" : "h-9")}>
          <h2 id={heading} class="min-w-0">
            <Show
              when={!empty()}
              fallback={
                <span class="flex items-center gap-2 opacity-70">
                  <span class="size-3.5 shrink-0" />
                  <GroupHeading status={props.status} count={0} />
                </span>
              }
            >
              <button
                type="button"
                class={toggleClass}
                aria-expanded={shown()}
                aria-controls={shown() ? rows : undefined}
                onClick={() => props.onToggle()}
              >
                <ChevronRight
                  aria-hidden="true"
                  class={cn(
                    "size-3.5 shrink-0 text-muted-foreground transition-transform",
                    shown() && "rotate-90",
                  )}
                />
                <GroupHeading status={props.status} count={props.issues.length} />
              </button>
            </Show>
          </h2>
          <Show when={props.status === "Backlog" && !s.readOnly()}>
            <NewInBacklog defaults={props.defaults} class="ml-auto" />
          </Show>
        </div>
      </div>
      <Show when={shown()}>
        <ul id={rows} class="flex flex-col">
          <For each={ids()}>
            {(id, i) => (
              <Show when={byId().get(id)}>
                {(issue) => (
                  <ListRow
                    issue={issue()}
                    scope={props.scope}
                    canDrag={props.canDrag}
                    prevId={ids()[i() - 1]}
                    nextId={ids()[i() + 1]}
                  />
                )}
              </Show>
            )}
          </For>
        </ul>
      </Show>
      <Show when={endLine()}>
        <DropIndicator edge="bottom" />
      </Show>
    </section>
  );
}
