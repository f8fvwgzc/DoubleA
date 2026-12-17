import { createUniqueId, For, Show } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { SquarePen } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useAgentName } from "~/lib/chat/agentName";
import { setPendingChat } from "~/lib/chat/open";
import { AGENT_PATH } from "~/lib/chat/paths";
import { chatStore } from "~/lib/chat/store";
import { chatSync } from "~/lib/chat/sync";
import { createPinDnd } from "./ChatListDnd";
import { ChatListPinned } from "./ChatListPinned";
import { ChatListRow } from "./ChatListRow";
import { ChatFailed } from "./ChatStates";

/**
 * The chats of a workspace (R82): a Pinned group the person orders by drag and drop (or Alt+ArrowUp/Down),
 * then the Recent ones, newest first. `onNew` runs after the New chat button opens the empty chat page (and
 * drops the unsaved chat the page held, lib/chat/open.ts).
 */
export function ChatList(props: { ws: string; onNew?: () => void }) {
  const navigate = useNavigate();
  const agentName = useAgentName(() => props.ws);
  const recentId = createUniqueId();
  const dnd = createPinDnd(() => props.ws);
  let scroller: HTMLDivElement | undefined;
  let nav: HTMLElement | undefined;
  const pinned = () => chatStore.pinned(props.ws);
  const recent = () => chatStore.recent(props.ws);

  const newChat = () => {
    setPendingChat(undefined);
    navigate(AGENT_PATH);
    props.onNew?.();
    // The composer stays mounted from a chat to the empty page (and below md it was hidden): take the person
    // to it once the page shows it.
    requestAnimationFrame(() =>
      nav?.closest("[data-chat-split]")?.querySelector<HTMLElement>("[data-chat-pane] textarea")?.focus(),
    );
  };
  /** Keyboard reorder: the row's node moves, so put the focus back on its link. */
  const step = (id: string, delta: -1 | 1) => {
    if (!dnd.step(id, delta)) return;
    requestAnimationFrame(() =>
      scroller?.querySelector<HTMLElement>(`[data-chat="${CSS.escape(id)}"] [data-chat-open]`)?.focus(),
    );
  };

  return (
    <nav ref={(el) => (nav = el)} aria-label={t("chat.list.label")} class="flex min-h-0 flex-1 flex-col">
      <header class="flex h-11 shrink-0 items-center justify-between gap-2 border-b px-3">
        <h2 class="text-sm font-medium">{t("chat.list.title")}</h2>
        <Button
          variant="ghost"
          size="icon"
          class="size-7 text-muted-foreground hover:text-foreground"
          aria-label={t("chat.list.newChat")}
          title={t("chat.list.newChat")}
          data-new-chat
          onClick={newChat}
        >
          <SquarePen aria-hidden="true" />
        </Button>
      </header>
      <div ref={(el) => (scroller = el)} class="min-h-0 flex-1 overflow-y-auto p-2">
        <Show when={pinned().length === 0 && recent().length === 0}>
          <Show
            when={chatStore.listState(props.ws) === "error"}
            fallback={<p class="px-2 py-1.5 text-sm text-muted-foreground">{t("chat.list.empty")}</p>}
          >
            <ChatFailed
              text={t("chat.list.loadFailed")}
              onRetry={() => void chatSync.load(props.ws, true)}
              class="flex flex-col items-start gap-2 px-2 py-1.5"
            />
          </Show>
        </Show>
        <ChatListPinned ws={props.ws} dnd={dnd} agentName={agentName} onStep={step} />
        <Show when={recent().length > 0}>
          <section aria-labelledby={recentId}>
            <h3 id={recentId} class="px-2 pb-1 text-xs font-medium text-muted-foreground">
              {t("chat.list.recent")}
            </h3>
            <ul class="flex flex-col">
              <For each={recent()}>
                {(c) => (
                  <li>
                    <ChatListRow
                      chat={c}
                      agentName={agentName(c.agent_key)}
                      dragging={dnd.dragId() === c.id}
                      onDragStart={(e) => dnd.start(e, c.id)}
                      onDragEnd={dnd.end}
                    />
                  </li>
                )}
              </For>
            </ul>
          </section>
        </Show>
      </div>
      <div aria-live="polite" class="sr-only">
        {dnd.announce()}
      </div>
    </nav>
  );
}
