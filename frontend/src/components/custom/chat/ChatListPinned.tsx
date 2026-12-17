import { createUniqueId, For, Show } from "solid-js";
import { t } from "~/i18n";
import { chatStore } from "~/lib/chat/store";
import { cn } from "~/lib/utils";
import { altKeyName, type PinDnd } from "./ChatListDnd";
import { ChatListRow } from "./ChatListRow";

/** Where a drop lands: a thin line above (or below, for the end) a pinned row. */
function DropLine(props: { end?: boolean }) {
  return (
    <span
      aria-hidden="true"
      class={cn(
        "pointer-events-none absolute inset-x-2 z-10 h-0.5 rounded-full bg-violet-500",
        props.end ? "-bottom-px" : "-top-px",
      )}
    />
  );
}

/**
 * The Pinned group (R82): only when there are pins, or as a drop zone while a Recent chat is dragged.
 * Rows reorder by drag and drop or Alt+ArrowUp/Down (`onStep`, which also keeps the focus on the row).
 */
export function ChatListPinned(props: {
  ws: string;
  dnd: PinDnd;
  agentName: (key: string) => string;
  onStep: (id: string, delta: -1 | 1) => void;
}) {
  const labelId = createUniqueId();
  const hintId = createUniqueId();
  const pins = () => chatStore.pinned(props.ws);
  const draggingRecent = () => {
    const id = props.dnd.dragId();
    return !!id && !pins().some((c) => c.id === id);
  };
  return (
    <Show when={pins().length > 0 || draggingRecent()}>
      {/* Drop target for mouse drag; keyboard users reorder with Alt+ArrowUp/Down and pin from the row menu. */}
      {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <section
        aria-labelledby={labelId}
        class="group/pins mb-3"
        onDragOver={(e) => props.dnd.overGroup(e)}
        onDragLeave={(e) => props.dnd.leaveGroup(e)}
        onDrop={(e) => props.dnd.drop(e)}
      >
        {/* oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- drop target */}
        <h3
          id={labelId}
          onDragOver={(e) => props.dnd.overAt(e, 0)}
          class="px-2 pb-1 text-xs font-medium text-muted-foreground"
        >
          {t("chat.list.pinned")}
        </h3>
        <Show
          when={pins().length > 0}
          fallback={
            // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- drop zone
            <div
              onDragOver={(e) => props.dnd.overAt(e, 0)}
              class={cn(
                "mx-1 rounded-md border border-dashed px-3 py-3 text-center text-xs text-muted-foreground",
                "transition-[background-color,border-color] duration-100 motion-reduce:transition-none",
                props.dnd.dropAt() === 0 && "border-violet-500/60 bg-violet-500/5",
              )}
            >
              {t("chat.list.dropHere")}
            </div>
          }
        >
          <ul class="flex flex-col">
            <For each={pins()}>
              {(c, i) => (
                // oxlint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- drop target
                <li class="relative" onDragOver={(e) => props.dnd.overRow(e, i())}>
                  <Show when={props.dnd.dropAt() === i()}>
                    <DropLine />
                  </Show>
                  <ChatListRow
                    chat={c}
                    agentName={props.agentName(c.agent_key)}
                    dragging={props.dnd.dragId() === c.id}
                    onMove={(d) => props.onStep(c.id, d)}
                    describedBy={hintId}
                    onDragStart={(e) => props.dnd.start(e, c.id)}
                    onDragEnd={props.dnd.end}
                  />
                  <Show when={i() === pins().length - 1 && props.dnd.dropAt() === pins().length}>
                    <DropLine end />
                  </Show>
                </li>
              )}
            </For>
          </ul>
          {/* Shown while a pinned row has keyboard focus; screen readers get it as the rows' description. */}
          <p
            id={hintId}
            class="hidden px-2 pt-1 text-xs text-muted-foreground group-has-[a:focus-visible]/pins:block"
          >
            {t("chat.list.moveHint", altKeyName())}
          </p>
        </Show>
      </section>
    </Show>
  );
}
