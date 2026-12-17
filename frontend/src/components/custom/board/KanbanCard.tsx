import { createSignal, Show } from "solid-js";
import { A } from "@solidjs/router";
import { isTemp } from "~/api/cache";
import type { Issue } from "~/api/types";
import { issueUrl } from "~/lib/links";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { AssigneeMenu } from "../issue/IssueMenus";
import { DropIndicator } from "./DropIndicator";
import { useFollowFocus } from "./followFocus";
import { KanbanCardMeta } from "./KanbanCardMeta";
import { useDragItem } from "./useDragItem";

/**
 * One Linear-style card. The whole card is a link to the issue (the title's link is stretched over it,
 * so Tab reaches it once); the pickers sit above that link and are the keyboard way to move a card.
 * Drag it to another column or place; a row still being created has no link, drag or menus.
 */
export function KanbanCard(props: {
  issue: Issue;
  scope: string;
  canDrag: boolean;
  prevId?: string;
  nextId?: string;
}) {
  const s = useSession();
  const [el, setEl] = createSignal<HTMLDivElement>();
  const pending = () => isTemp(props.issue.id);
  const locked = () => s.readOnly() || pending();
  const dnd = useDragItem({
    el,
    issue: () => props.issue,
    scope: props.scope,
    enabled: () => props.canDrag && !pending(),
    prevId: () => props.prevId,
    nextId: () => props.nextId,
  });
  // Moved here by its status picker: focus comes along (see followFocus).
  useFollowFocus(
    () => props.issue.id,
    () => el()?.querySelector<HTMLElement>("a[href]"),
  );
  return (
    <div
      ref={setEl}
      class={cn(
        "relative flex flex-col gap-1.5 rounded-md border bg-card p-2.5 text-sm shadow-xs transition-[border-color,opacity]",
        "hover:border-foreground/20 has-[a:focus-visible]:ring-2 has-[a:focus-visible]:ring-ring/50",
        dnd.dragging() && "opacity-40",
        pending() && "opacity-60",
      )}
    >
      <div class="flex h-5 items-center gap-2 text-xs text-muted-foreground">
        <span class="tabular-nums">{props.issue.identifier}</span>
        <span class="relative z-10 ml-auto">
          <AssigneeMenu issue={props.issue} disabled={locked()} />
        </span>
      </div>
      <Show
        when={!pending()}
        fallback={<span class="line-clamp-2 leading-snug font-medium">{props.issue.title}</span>}
      >
        {/* draggable=false: a drag that starts on the title moves the card, not the link's URL. */}
        <A
          href={issueUrl(props.issue.identifier)}
          draggable={false}
          class="line-clamp-2 leading-snug font-medium outline-none after:absolute after:inset-0 after:rounded-md"
        >
          {props.issue.title}
        </A>
      </Show>
      <KanbanCardMeta issue={props.issue} locked={locked()} />
      <Show when={dnd.edge()}>{(e) => <DropIndicator edge={e()} gap />}</Show>
    </div>
  );
}
