import { createMemo, Show } from "solid-js";
import { useLocation, useNavigate } from "@solidjs/router";
import { PhoneOff } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { pendingChat, setPendingChat } from "~/lib/chat/open";
import { AGENT_PATH, chatPath, onAgentPage, pathNumber } from "~/lib/chat/paths";
import { chatStore } from "~/lib/chat/store";
import { cn } from "~/lib/utils";
import { liveVoice } from "~/lib/voice/live";

/**
 * A live voice call outlives every view (lib/voice/live.ts, R82). While its chat is on no screen (not the
 * chat the Agent page shows, nor the one in the open side panel), this pill keeps it in reach: the chat's
 * name, Open and End. Bottom right, lifted above a composer there; dialogs stay above it.
 */
export function LiveCallPill(props: {
  ws: string | null;
  /** The chat the open side panel shows, if the panel is open. */
  panelChat: string | undefined;
  panelOpen: boolean;
}) {
  const loc = useLocation();
  const navigate = useNavigate();
  const onAgents = () => onAgentPage(loc.pathname);
  /** The chat the Agent page shows: the one numbered in its address, else its unsaved one (lib/chat/open.ts). */
  const pageChat = () => {
    if (!onAgents()) return undefined;
    const n = pathNumber(loc.pathname);
    if (n === undefined) return pendingChat();
    return props.ws ? chatStore.byNumber(props.ws, n)?.id : undefined;
  };
  const call = createMemo(() => {
    const c = chatStore.get(liveVoice.active());
    return c && c.id !== pageChat() && c.id !== props.panelChat ? c : undefined;
  });
  const title = () => call()?.title || t("chat.untitled");
  const open = () => {
    const c = call();
    if (!c) return;
    if (c.number > 0) navigate(chatPath(c.number));
    else {
      setPendingChat(c.id);
      navigate(AGENT_PATH);
    }
    // The pill goes away with the chat on screen: hand the focus to that chat's composer once it is there.
    focusSoon(() => document.querySelector<HTMLElement>("[data-chat-pane] textarea"));
  };

  return (
    <Show when={call()}>
      {(c) => (
        <section
          aria-label={t("chat.live.region")}
          class={cn(
            "fixed right-4 bottom-4 z-40 flex max-w-[calc(100vw-2rem)] items-center gap-2 rounded-full border bg-background py-1 pr-1 pl-3 shadow-lg",
            (onAgents() || props.panelOpen) && "bottom-32",
            props.panelOpen && "md:right-84 md:bottom-4",
          )}
        >
          <span
            aria-hidden="true"
            class="size-2 shrink-0 animate-pulse rounded-full bg-emerald-500 motion-reduce:animate-none"
          />
          <span class="flex min-w-0 flex-col text-xs leading-tight">
            <span class="font-medium">{t("chat.live.label")}</span>
            <span class="max-w-40 truncate text-muted-foreground">{title()}</span>
          </span>
          <Button
            size="sm"
            variant="ghost"
            class="rounded-full"
            aria-label={t("chat.live.open", title())}
            onClick={open}
          >
            {t("chat.live.openShort")}
          </Button>
          <Button
            size="icon"
            variant="destructive"
            class="size-8 rounded-full"
            aria-label={t("voice.live.stop")}
            title={t("voice.live.stop")}
            onClick={() => endCall(c().id)}
          >
            <PhoneOff aria-hidden="true" />
          </Button>
        </section>
      )}
    </Show>
  );
}

/** End the call; its pill (and the button pressed) is gone, so focus a composer, else the top bar's chat toggle. */
function endCall(id: string) {
  liveVoice.end(id);
  focusSoon(() =>
    document.querySelector<HTMLElement>(
      '#chat-panel textarea, [data-chat-pane] textarea, [aria-controls="chat-panel"]',
    ),
  );
}

/** Focus what `find` returns within a few frames (a lazy page may still be mounting it). */
function focusSoon(find: () => HTMLElement | null, tries = 10) {
  requestAnimationFrame(() => {
    const el = find();
    if (el) el.focus();
    else if (tries > 1) focusSoon(find, tries - 1);
  });
}
