import { createEffect, createSignal, on, onCleanup, Show, untrack } from "solid-js";
import { useNavigate, useParams } from "@solidjs/router";
import { ArrowLeft } from "lucide-solid";
import { useConfig } from "~/api/queries/session";
import { ChatList } from "~/components/custom/chat/ChatList";
import { ChatSplit } from "~/components/custom/chat/ChatSplit";
import { ChatFailed, ChatLoading, ChatMissing } from "~/components/custom/chat/ChatStates";
import { ChatThread } from "~/components/custom/chat/ChatThread";
import { Composer } from "~/components/custom/chat/Composer";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { pendingChat, setPendingChat } from "~/lib/chat/open";
import { AGENT_PATH, chatPath, convoNumber, isChatNumber } from "~/lib/chat/paths";
import { chatStore } from "~/lib/chat/store";
import { chatSync } from "~/lib/chat/sync";
import type { Chat } from "~/lib/chat/types";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import NotFound from "./NotFound";

/**
 * "/agent" and "/agent/:convoId" (agentic only, R82, R85; the id is the chat's number): chat with the workspace's agents. The chat list on
 * the left, the open chat (or a new one) on the right. Creating and editing agents, proposals, the skill
 * registry and the OpenAI key live on /organization.
 */
export default function AgentsPage() {
  const s = useSession();
  const config = useConfig();
  // NON_AGENTIC=TRUE: the route answers like an unknown one (R39) and fetches nothing, since every hook lives
  // in AgentsBody. Nothing shows until the config is known, so a deep link never flashes "not found".
  return (
    <Show
      when={s.agentic()}
      fallback={
        <Show when={config.isSuccess}>
          <NotFound />
        </Show>
      }
    >
      <AgentsBody />
    </Show>
  );
}

function AgentsBody() {
  const s = useSession();
  usePageMeta(() => ({ title: t("routes.agents"), crumbs: [] }));
  // Guests may not use agents (Cedar): no chats for them.
  return (
    <Show
      when={s.can("agent.use")}
      fallback={<p class="p-6 text-sm text-muted-foreground">{t("chat.guest")}</p>}
    >
      <Show when={s.wsId()}>{(ws) => <ChatPage ws={ws()} />}</Show>
    </Show>
  );
}

function ChatPage(props: { ws: string }) {
  const params = useParams();
  const navigate = useNavigate();
  // Below md the list and the chat take turns; New chat there opens the empty composer.
  const [composing, setComposing] = createSignal(false);
  const number = () => convoNumber(params.convoId);
  // A chat with no number yet (its reply has not started, or its first send failed) shows at /agent (open.ts).
  const pending = () => {
    const c = chatStore.get(pendingChat());
    return c?.ws === props.ws ? c : undefined;
  };
  const chat = () => (number() === undefined ? pending() : chatStore.byNumber(props.ws, number()));
  const hasChats = () => chatStore.pinned(props.ws).length + chatStore.recent(props.ws).length > 0;
  const canGoBack = () => number() !== undefined || composing() || !!pending();
  const back = () => {
    setComposing(false);
    setPendingChat(undefined);
    navigate(AGENT_PATH);
  };
  const newChat = () => {
    setPendingChat(undefined);
    setComposing(true);
  };
  // Untracked: load reads the list state, and a failure must not start it again (no retry loop).
  createEffect(
    on(
      () => props.ws,
      (ws) => void chatSync.load(ws),
    ),
  );
  // An old link or another tab's chat: fetch it by number once the list is in and lacks it. Once per number:
  // a number being fetched, or one the server does not have, is not asked for again.
  createEffect(() => {
    const n = number();
    const list = chatStore.listState(props.ws);
    if (!isChatNumber(n) || (list !== "ready" && list !== "error")) return;
    if (!chatStore.byNumber(props.ws, n) && chatStore.numberState(props.ws, n) === undefined)
      untrack(() => void chatSync.byNumber(props.ws, n));
  });
  createEffect(on(number, (n) => n !== undefined && setPendingChat(undefined)));
  createEffect(() => {
    const n = pending()?.number;
    if (n && number() === undefined) navigate(chatPath(n), { replace: true });
  });
  // Leaving the page leaves its unsaved chat too: the Agent link opens the empty page next time.
  onCleanup(() => setPendingChat(undefined));
  const missing = () => {
    const n = number();
    if (n === undefined || chat()) return false;
    return !isChatNumber(n) || chatStore.numberState(props.ws, n) === "missing";
  };
  /** Reading /agent/<n> failed (not "not there"): offer to read it again. */
  const failed = () => {
    const n = number();
    return n !== undefined && !chat() && chatStore.numberState(props.ws, n) === "error";
  };
  const retry = () => void chatSync.byNumber(props.ws, number()!, true);
  usePageMeta(() => {
    const c = chat();
    return { title: t("routes.agents"), crumbs: c ? [{ label: c.title || t("chat.untitled") }] : [] };
  });
  const created = (c: Chat) => {
    setPendingChat(c.id);
    setComposing(true); // below md the new chat stays on screen while its first reply starts
  };
  return (
    <ChatSplit showPane={canGoBack() || !hasChats()} list={<ChatList ws={props.ws} onNew={newChat} />}>
      <Show when={canGoBack() && hasChats()}>
        <div class="flex h-11 shrink-0 items-center border-b px-2 md:hidden">
          <Button variant="ghost" size="sm" onClick={back}>
            <ArrowLeft aria-hidden="true" />
            {t("chat.back")}
          </Button>
        </div>
      </Show>
      <Show when={!missing()} fallback={<ChatMissing onNew={newChat} />}>
        <Show when={!failed()} fallback={<ChatFailed text={t("chat.loadFailed")} onRetry={retry} />}>
          <Show when={number() === undefined || chat()} fallback={<ChatLoading />}>
            <ChatMain ws={props.ws} chat={chat()} onCreated={created} />
          </Show>
        </Show>
      </Show>
    </ChatSplit>
  );
}

/**
 * The open chat, or when there is none a heading (sending creates the chat and opens it). One composer below
 * both, never remounted between them (nor between chats), so its focus and a live call carry over.
 */
function ChatMain(props: { ws: string; chat: Chat | undefined; onCreated: (c: Chat) => void }) {
  return (
    <div class="flex min-h-0 flex-1 flex-col overflow-y-auto">
      <Show
        when={props.chat}
        fallback={
          <h1 class="mt-auto px-4 pt-10 pb-6 text-center text-2xl font-semibold tracking-tight">
            {t("chat.home.heading")}
          </h1>
        }
      >
        {(c) => (
          // Keyed by id: another chat mounts its own log, so screen readers never hear its history as new.
          <Show when={c().id} keyed>
            {(_id) => (
              <>
                <h1 class="sr-only">{c().title || t("chat.untitled")}</h1>
                <ChatThread chat={c()} />
              </>
            )}
          </Show>
        )}
      </Show>
      <div class={cn("mx-auto w-full max-w-3xl shrink-0 px-4", props.chat ? "pt-2 pb-4" : "mb-auto pb-10")}>
        <Composer ws={props.ws} chatId={props.chat?.id} autofocus onCreated={props.onCreated} />
      </div>
    </div>
  );
}
