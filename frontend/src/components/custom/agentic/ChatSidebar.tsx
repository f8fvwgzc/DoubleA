import { createEffect, createMemo, createSignal, For, on, Show, type JSX } from "solid-js";
import { useLocation, useNavigate } from "@solidjs/router";
import { ArrowRight, Bot, Check, ChevronDown, SquarePen, X } from "lucide-solid";
import { ChatThread } from "~/components/custom/chat/ChatThread";
import { Composer } from "~/components/custom/chat/Composer";
import { Button } from "~/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { chatOpen, setChatOpen, setPendingChat } from "~/lib/chat/open";
import { chatPath, onAgentPage } from "~/lib/chat/paths";
import { chatStore } from "~/lib/chat/store";
import { chatSync } from "~/lib/chat/sync";
import type { Chat } from "~/lib/chat/types";
import { useSession } from "~/lib/session";
import { useIssueContext } from "./issueContext";
import { LiveCallPill } from "./LiveCallPill";

/** The panel's chat; kept while the panel is closed. None: the first message starts a new chat. */
const [currentId, setCurrentId] = createSignal<string>();

/**
 * The chat side panel (R45, R82): the same chats as the Agent page, on the shared chat store, with the
 * same thread and composer. Only inside <Agentic>, never for guests (Cedar) nor on /agent (that page is
 * the chat). Below md it covers the screen. Opening it moves focus to its composer; closing gives it back.
 * Also the pill of a live voice call whose chat is on no screen (LiveCallPill), on every page.
 */
export function ChatSidebar() {
  const s = useSession();
  const loc = useLocation();
  const onAgents = () => onAgentPage(loc.pathname);
  let panel: HTMLElement | undefined;
  let opener: HTMLElement | undefined;
  createEffect(
    on(chatOpen, (open) => {
      const active = document.activeElement;
      if (open) {
        opener = active instanceof HTMLElement && active !== document.body ? active : undefined;
        if (panel?.isConnected) panel.querySelector("textarea")?.focus();
      } else if ((!active || active === document.body) && opener?.isConnected) {
        opener.focus(); // focus was in the panel, which is gone now
      }
    }),
  );
  const panelOpen = () => s.can("agent.use") && !onAgents() && chatOpen() && !!s.wsId();
  const panelChat = () => {
    const c = chatStore.get(currentId());
    return panelOpen() && c?.ws === s.wsId() ? c.id : undefined;
  };
  return (
    <>
      <Show when={panelOpen() && s.wsId()}>{(ws) => <ChatPanel ws={ws()} ref={(el) => (panel = el)} />}</Show>
      {/* After the panel: on a phone the panel covers the screen, and the pill stays above it. */}
      <LiveCallPill ws={s.wsId()} panelChat={panelChat()} panelOpen={panelOpen()} />
    </>
  );
}

/** Esc closes the panel (menus and dialogs in it are portals, so their Esc never gets here). */
const closeOnEscape = (e: KeyboardEvent) => {
  if (e.key === "Escape" && !e.defaultPrevented && !e.isComposing) setChatOpen(false);
};

function ChatPanel(props: { ws: string; ref: (el: HTMLElement) => void }) {
  const navigate = useNavigate();
  // Untracked: load reads the list state, and a failure must not start it again (no retry loop).
  createEffect(
    on(
      () => props.ws,
      (ws) => void chatSync.load(ws),
    ),
  );
  const chat = () => {
    const c = chatStore.get(currentId());
    return c?.ws === props.ws ? c : undefined;
  };
  const context = useIssueContext(() => props.ws);
  /** A chat with no number yet opens as the page's unsaved chat (lib/chat/open.ts); none: the empty page. */
  const openPage = () => {
    const c = chat();
    setPendingChat(c && !c.number ? c.id : undefined);
    navigate(chatPath(c?.number));
    setChatOpen(false);
  };
  return (
    <aside
      ref={props.ref}
      id="chat-panel"
      aria-label={t("thread.panel.label")}
      on:keydown={closeOnEscape}
      class="fixed inset-0 z-40 flex flex-col bg-background md:static md:z-auto md:w-80 md:shrink-0 md:border-l"
    >
      <header class="flex h-12 shrink-0 items-center gap-1 border-b px-2">
        <ChatPicker ws={props.ws} current={chat()} />
        <IconButton label={t("thread.panel.openPage")} onClick={openPage}>
          <ArrowRight />
        </IconButton>
        <IconButton label={t("thread.panel.close")} onClick={() => setChatOpen(false)}>
          <X />
        </IconButton>
      </header>
      <Show
        when={chat()}
        fallback={
          <div class="flex min-h-0 flex-1 flex-col items-center justify-center gap-2 p-6 text-center text-sm text-muted-foreground">
            <Bot aria-hidden="true" class="size-6 text-violet-500/70" />
            <p>
              {context()?.issue
                ? t("thread.panel.emptyIssue", (context()!.task ?? context()!.issue).identifier)
                : t("thread.panel.empty")}
            </p>
          </div>
        }
      >
        {(c) => (
          // Keyed by id: another chat mounts its own log, so screen readers never hear its history as new.
          <Show when={c().id} keyed>
            {(_id) => <ChatThread chat={c()} compact />}
          </Show>
        )}
      </Show>
      <div class="shrink-0 border-t p-2">
        <Composer
          ws={props.ws}
          chatId={chat()?.id}
          compact
          context={context()}
          onCreated={(c) => setCurrentId(c.id)}
        />
      </div>
    </aside>
  );
}

const title = (c?: Chat) => c?.title || t("chat.untitled");

function ChatPicker(props: { ws: string; current?: Chat }) {
  const pinned = createMemo(() => chatStore.pinned(props.ws));
  const recent = createMemo(() => chatStore.recent(props.ws));
  const item = (c: Chat) => (
    <DropdownMenuItem onSelect={() => setCurrentId(c.id)}>
      <span class="min-w-0 flex-1 truncate">{title(c)}</span>
      <Show when={c.id === props.current?.id}>
        <Check aria-hidden="true" class="opacity-60" />
      </Show>
    </DropdownMenuItem>
  );
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={t("thread.panel.pick", title(props.current))}
        class="flex h-8 min-w-0 flex-1 items-center gap-1.5 rounded-md px-2 text-sm font-medium transition-colors outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring/50"
      >
        <Bot aria-hidden="true" class="size-4 shrink-0 text-violet-500" />
        <span class="truncate">{title(props.current)}</span>
        <ChevronDown aria-hidden="true" class="size-3.5 shrink-0 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="max-h-80 w-72 overflow-y-auto">
        <DropdownMenuItem onSelect={() => setCurrentId(undefined)}>
          <SquarePen aria-hidden="true" />
          {t("thread.panel.newChat")}
        </DropdownMenuItem>
        <Group label={t("thread.panel.pinned")} chats={pinned()} item={item} />
        <Group label={t("thread.panel.recent")} chats={recent()} item={item} />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function Group(props: { label: string; chats: Chat[]; item: (c: Chat) => JSX.Element }) {
  return (
    <Show when={props.chats.length}>
      <DropdownMenuSeparator />
      <div class="px-2 py-1 text-xs text-muted-foreground">{props.label}</div>
      <For each={props.chats}>{(c) => props.item(c)}</For>
    </Show>
  );
}

function IconButton(props: { label: string; onClick: () => void; children: JSX.Element }) {
  return (
    <Button
      size="icon"
      variant="ghost"
      class="size-8 shrink-0 text-muted-foreground transition-colors hover:text-foreground"
      aria-label={props.label}
      title={props.label}
      onClick={() => props.onClick()}
    >
      {props.children}
    </Button>
  );
}
