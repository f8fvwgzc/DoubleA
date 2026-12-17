import { createSignal, Show } from "solid-js";
import { A, useNavigate, useParams } from "@solidjs/router";
import { AudioLines, GripVertical, LoaderCircle } from "lucide-solid";
import { Input } from "~/components/ui/input";
import { t } from "~/i18n";
import { pendingChat, setPendingChat } from "~/lib/chat/open";
import { AGENT_PATH, chatPath, convoNumber } from "~/lib/chat/paths";
import { chatStore } from "~/lib/chat/store";
import type { Chat } from "~/lib/chat/types";
import { useLookup } from "~/lib/lookup";
import { cn } from "~/lib/utils";
import { liveVoice } from "~/lib/voice/live";
import { altKeyName } from "./ChatListDnd";
import { ChatListRowMenu } from "./ChatListRowMenu";

/**
 * "ENG-12.3 Add tests · Web app": what the chat is about (the task, else the issue, and the project; the
 * scope's project when no issue names one); else the agent it talks to.
 */
export function chatSubtitle(chat: Chat, agentName: string, scopeProject?: string) {
  const ref = chat.task ?? chat.issue;
  const project = chat.project?.name ?? scopeProject ?? "";
  const parts = [ref ? `${ref.identifier} ${ref.title}` : "", project].filter(Boolean);
  return parts.length ? parts.join(" · ") : agentName;
}

/**
 * One chat in the list (R82): a link to /agent/<number> (R85), the name, then in small light gray what it is
 * about. A chat with no number yet is a button that opens it on /agent (lib/chat/open.ts) and cannot be dragged.
 * Pinned rows (`onMove`) show a drag handle and reorder with Alt+ArrowUp/Down.
 */
export function ChatListRow(props: {
  chat: Chat;
  agentName: string;
  onMove?: (delta: -1 | 1) => void;
  /** Id of the keyboard reorder hint (pinned rows). */
  describedBy?: string;
  dragging?: boolean;
  onDragStart?: (e: DragEvent) => void;
  onDragEnd?: () => void;
}) {
  const navigate = useNavigate();
  const params = useParams();
  const lookup = useLookup();
  const [editing, setEditing] = createSignal(false);
  let link: HTMLElement | undefined;
  let input: HTMLInputElement | undefined;
  const title = () => props.chat.title || t("chat.untitled");
  const saved = () => props.chat.number > 0;
  /** The chat the page shows: the one numbered in the URL, else its unsaved chat. */
  const isOpen = () => {
    const n = convoNumber(params.convoId);
    return n === undefined ? props.chat.id === pendingChat() : saved() && props.chat.number === n;
  };
  const openUnsaved = () => {
    setPendingChat(props.chat.id);
    navigate(AGENT_PATH);
  };

  const startRename = () => {
    setEditing(true);
    // After the menu closes and hands focus back to its trigger.
    setTimeout(() =>
      setTimeout(() => {
        input?.focus();
        input?.select();
      }),
    );
  };
  const finish = (save: boolean, refocus: boolean) => {
    if (!editing()) return;
    if (save && input && input.value.trim() !== props.chat.title)
      chatStore.rename(props.chat.id, input.value);
    setEditing(false);
    if (refocus) link?.focus();
  };
  const onLinkKey = (e: KeyboardEvent) => {
    if (!props.onMove || !e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    props.onMove(e.key === "ArrowUp" ? -1 : 1);
  };
  const onInputKey = (e: KeyboardEvent) => {
    if (e.key === "Enter") {
      e.preventDefault();
      finish(true, true);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      finish(false, true);
    }
  };
  const OPEN =
    "flex w-full min-w-0 flex-col gap-0.5 rounded-md py-1.5 pr-8 pl-4 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50";
  const body = () => (
    <>
      <span class="flex min-w-0 items-center gap-1.5">
        <span class={cn("truncate text-sm", isOpen() && "font-medium")}>{title()}</span>
        <Show when={liveVoice.state(props.chat.id)}>
          <AudioLines aria-hidden="true" class="size-3 shrink-0 text-emerald-600 dark:text-emerald-400" />
          <span class="sr-only">{t("chat.row.live")}</span>
        </Show>
        <Show when={props.chat.busy}>
          <LoaderCircle
            aria-hidden="true"
            class="size-3 shrink-0 animate-spin text-violet-500 motion-reduce:animate-none"
          />
          <span class="sr-only">{t("chat.row.busy")}</span>
        </Show>
      </span>
      <span class="truncate text-xs text-muted-foreground">
        {chatSubtitle(props.chat, props.agentName, lookup.project(props.chat.scope.project_id)?.name)}
      </span>
    </>
  );

  return (
    <div
      data-chat={props.chat.id}
      draggable={!editing() && !!props.chat.serverId}
      onDragStart={(e) => props.onDragStart?.(e)}
      onDragEnd={() => props.onDragEnd?.()}
      class={cn(
        "group relative rounded-md transition-[background-color,opacity] duration-100 motion-reduce:transition-none",
        isOpen() ? "bg-accent" : "hover:bg-accent/60",
        props.dragging && "opacity-50",
      )}
    >
      <Show when={props.onMove}>
        <span
          aria-hidden="true"
          title={t("chat.list.dragHint", altKeyName())}
          class="absolute top-2 left-0 flex cursor-grab text-muted-foreground opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 [&_svg]:size-3.5"
        >
          <GripVertical />
        </span>
      </Show>
      <Show
        when={!editing()}
        fallback={
          <div class="py-1 pr-1 pl-3">
            <Input
              ref={(el) => (input = el)}
              value={props.chat.title}
              placeholder={t("chat.untitled")}
              aria-label={t("chat.row.renameLabel")}
              maxLength={200}
              onKeyDown={onInputKey}
              onBlur={() => finish(true, false)}
              class="h-8"
            />
          </div>
        }
      >
        <Show
          when={saved()}
          fallback={
            <button
              type="button"
              ref={(el) => (link = el)}
              data-chat-open
              aria-current={isOpen() ? "page" : undefined}
              onClick={openUnsaved}
              class={OPEN}
            >
              {body()}
            </button>
          }
        >
          <A
            ref={(el: HTMLAnchorElement) => (link = el)}
            href={chatPath(props.chat.number)}
            end
            data-chat-open
            draggable={false}
            onKeyDown={onLinkKey}
            aria-keyshortcuts={props.onMove ? "Alt+ArrowUp Alt+ArrowDown" : undefined}
            aria-describedby={props.describedBy}
            class={OPEN}
          >
            {body()}
          </A>
        </Show>
        <ChatListRowMenu chat={props.chat} title={title()} open={isOpen()} onRename={startRename} />
      </Show>
    </div>
  );
}
