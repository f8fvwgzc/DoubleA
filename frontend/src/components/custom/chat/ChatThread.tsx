import { createEffect, createMemo, createSignal, For, on, Show } from "solid-js";
import { ArrowDown } from "lucide-solid";
import { t } from "~/i18n";
import { useAgentName } from "~/lib/chat/agentName";
import { chatSync } from "~/lib/chat/sync";
import type { Chat } from "~/lib/chat/types";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { ChatMessage } from "./ChatMessage";
import { ChatFailed } from "./ChatStates";
import { createAnnouncer } from "./threadAnnouncer";

/** Pixels from the bottom that still count as "reading the latest". */
const NEAR = 80;

/**
 * The messages of one chat (R82), on the Agent page (centered, max-w-3xl) and in the side panel (compact,
 * full width). New content scrolls into view only while the reader is at the bottom; scrolled up, a
 * "Jump to latest" button brings them back instead of pulling the page away from what they read.
 */
export function ChatThread(props: { chat: Chat; compact?: boolean }) {
  const s = useSession();
  const nameOf = useAgentName(s.wsId);
  // A chat from the list comes without its messages: read them the first time it is shown.
  createEffect(() => {
    if (!props.chat.loaded) void chatSync.messages(props.chat.id);
  });
  const agentName = () => nameOf(props.chat.agent_key);
  /** The first agent message after each of mine shows who answers. */
  const heads = createMemo(() => {
    const out = new Set<string>();
    let named = false;
    for (const m of props.chat.messages) {
      if (m.who === "me") named = false;
      else if (m.who === "agent" && !named) {
        out.add(m.id);
        named = true;
      }
    }
    return out;
  });

  const said = createAnnouncer(() => props.chat);

  let box: HTMLDivElement | undefined;
  const [near, setNear] = createSignal(true);
  const measure = () => {
    if (box) setNear(box.scrollHeight - box.scrollTop - box.clientHeight < NEAR);
  };
  const toBottom = (smooth = false) => {
    if (!box) return;
    const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    box.scrollTo({ top: box.scrollHeight, behavior: smooth && !still ? "smooth" : "auto" });
  };
  // Memos: the chat's store object is replaced on every server update, which alone must not scroll.
  const id = createMemo(() => props.chat.id);
  /** The log shows once there is something to show: a chat from the list waits for its history. */
  const shown = createMemo(() => props.chat.loaded || props.chat.messages.length > 0);
  const tick = createMemo(() => {
    const m = props.chat.messages;
    return `${m.length}:${m.at(-1)?.text.length}:${props.chat.busy}`;
  });
  // Open at the latest message: when the log first shows, and when another chat takes this thread's place.
  createEffect(
    on([id, shown], ([, visible]) => {
      if (!visible) return;
      toBottom();
      setNear(true);
    }),
  );
  // New content (a message, streamed text, the typing dots): follow it only when the reader is at the
  // bottom, or when the reader just sent a message.
  createEffect(
    on(
      tick,
      () => {
        if (near() || props.chat.messages.at(-1)?.who === "me") toBottom();
      },
      { defer: true },
    ),
  );

  return (
    <div class="relative flex min-h-0 flex-1 flex-col">
      {/* Mounted with its messages in place: a live region reads what is added later, never the history. */}
      <Show
        when={shown()}
        fallback={
          <Show
            when={chatSync.historyFailed(props.chat.id)}
            fallback={
              <p class="m-auto p-6 text-sm text-muted-foreground" aria-busy="true">
                {t("thread.loading")}
              </p>
            }
          >
            <ChatFailed
              text={t("thread.loadFailed")}
              onRetry={() => void chatSync.messages(props.chat.id)}
              class="m-auto flex flex-col items-center gap-2 p-6 text-center"
            />
          </Show>
        }
      >
        <div
          ref={(el) => (box = el)}
          role="log"
          aria-live="polite"
          aria-relevant="additions"
          aria-busy={props.chat.busy}
          aria-label={t("thread.label")}
          onScroll={measure}
          class="min-h-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset"
        >
          <div
            class={cn(
              "mx-auto flex w-full flex-col text-sm",
              props.compact ? "gap-3 p-3" : "max-w-3xl gap-5 px-4 py-6",
            )}
          >
            <For each={props.chat.messages}>
              {(m, i) => (
                <ChatMessage
                  msg={m}
                  agentName={heads().has(m.id) ? agentName() : undefined}
                  streaming={props.chat.busy && i() === props.chat.messages.length - 1}
                />
              )}
            </For>
          </div>
        </div>
      </Show>
      <Show when={!near()}>
        <button
          type="button"
          onClick={() => toBottom(true)}
          class="absolute bottom-3 left-1/2 inline-flex -translate-x-1/2 items-center gap-1.5 rounded-full border bg-background px-3 py-1 text-xs font-medium text-muted-foreground shadow-sm transition-colors outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          <ArrowDown aria-hidden="true" class="size-3.5" />
          {t("thread.jump")}
        </button>
      </Show>
      <div aria-live="polite" aria-atomic="true" class="sr-only">
        {said()}
      </div>
    </div>
  );
}
