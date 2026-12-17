import { createEffect, createSignal, on, onMount, Show } from "solid-js";
import { t } from "~/i18n";
import { send, stop } from "~/lib/chat/send";
import { chatStore } from "~/lib/chat/store";
import type { Chat, ChatRef, ChatSettings } from "~/lib/chat/types";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { AttachChips, createAttachments } from "./AttachButton";
import { ComposerBar } from "./ComposerBar";
import { ComposerContext } from "./ComposerContext";
import { insertAt, useComposerAgent } from "./composerText";

const MAX_CHARS = 20_000;
/** About ten lines; past that the textarea scrolls. */
const MAX_HEIGHT = 240;
/** Unsent text per chat (`new:<ws>`: the next new chat), so switching chats neither loses nor moves it. */
const unsent = new Map<string, string>();

export type ComposerProps = {
  ws: string;
  /** The chat to write in; without it the first message creates one from the draft settings. */
  chatId?: string;
  onCreated?: (chat: Chat) => void;
  /** The side panel: one bar, no scope and skills row. */
  compact?: boolean;
  autofocus?: boolean;
  /** What a new chat is about (the issue, task or project page it was started from). */
  context?: About;
};
type About = { issue?: ChatRef | null; task?: ChatRef | null; project?: { id: string; name: string } | null };

/**
 * The chat composer (R82): a growing textarea and its bar. Enter sends, Shift+Enter is a new line, IME
 * composition never sends. Settings belong to the chat, or to the draft until the chat exists.
 */
export function Composer(props: ComposerProps) {
  const s = useSession();
  const att = createAttachments();
  const [text, setText] = createSignal("");
  const [sending, setSending] = createSignal(false);
  let area: HTMLTextAreaElement | undefined;
  let made: string | undefined; // the chat this composer created: its text goes along to it

  const chat = () => chatStore.get(props.chatId);
  const settings = (): ChatSettings => chat() ?? chatStore.draft(props.ws);
  const busy = () => !!chat()?.busy;
  const disabled = () => !s.can("agent.use");
  const agent = useComposerAgent(
    () => props.ws,
    () => settings().agent_key,
  );
  /** None to answer (R89): NoAgents in place of the picker, no Send. While the list loads the server decides. */
  const noAgents = () => !disabled() && agent.none();
  const onSettings = (patch: Partial<ChatSettings>) => {
    const c = chat();
    if (!c) return chatStore.setDraft(props.ws, patch);
    if (patch.agent_key && patch.agent_key !== c.agent_key && c.busy) stop(c.id); // another agent answers next
    chatStore.setSettings(c.id, patch);
  };
  /** A new chat from the draft; `show`: onCreated puts it on screen (it may navigate to it). */
  const createChat = (show = true, about: About | undefined = props.context): Chat => {
    const { issue, task, project } = about ?? {};
    const c = chatStore.create({ ws: props.ws, issue, task, project });
    if (!show) return c;
    made = c.id;
    props.onCreated?.(c);
    return c;
  };
  /** The chat to send in: this one, else a new one (live voice needs one too). */
  const ensureChat = (): Chat => chat() ?? createChat();
  const key = (id: string | undefined) => id ?? `new:${props.ws}`;
  createEffect(
    on(
      () => props.chatId,
      (id, prev) => {
        if (id && id === made) return void (made = undefined);
        if (text()) unsent.set(key(prev), text());
        setText(unsent.get(key(id)) ?? "");
        unsent.delete(key(id));
      },
      { defer: true },
    ),
  );

  const submit = async () => {
    const raw = text();
    const message = raw.trim();
    if (!message || busy() || sending() || disabled() || noAgents()) return;
    // The chat on screen at Enter gets the message, even if another one is picked while uploads finish.
    const target = chat();
    const about = props.context;
    setSending(true);
    const picked = att.items().map((u) => u.uid);
    try {
      const files = await att.settle(new Set(picked)); // their uploads finish first; failed ones are left out
      if (target && !chatStore.get(target.id)) {
        // Deleted meanwhile: the page left it first, so its text was put aside; it comes back to the box.
        unsent.delete(key(target.id));
        if (!text()) setText(raw);
        return;
      }
      if (target && chatStore.get(target.id)?.busy) return; // a live call's ask came first: text, files stay
      for (const uid of picked) att.remove(uid);
      const shown = chat()?.id === target?.id;
      if (shown) setText("");
      else unsent.delete(key(target?.id));
      // Another chat picked meanwhile: the new one is made without taking the view (or that chat's text).
      void send((target ?? createChat(shown, about)).id, message, files);
    } finally {
      setSending(false);
    }
  };

  /** A voice note's text goes where the cursor is (or at the end), then the box gets focus back. */
  const insert = (said: string) => {
    const v = text();
    const r = insertAt(v, said, area?.selectionStart ?? v.length, area?.selectionEnd ?? v.length, MAX_CHARS);
    setText(r.text);
    queueMicrotask(() => {
      area?.focus();
      area?.setSelectionRange(r.caret, r.caret);
    });
  };

  const fit = () => {
    if (!area) return;
    area.style.height = "auto";
    area.style.height = `${Math.min(area.scrollHeight, MAX_HEIGHT)}px`;
  };
  createEffect(on(text, () => fit()));
  onMount(() => props.autofocus && area?.focus());

  return (
    <div class="flex w-full min-w-0 flex-col gap-2">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void submit();
        }}
        class="rounded-xl border bg-background shadow-sm transition-[border-color,box-shadow] has-[textarea:focus-visible]:border-ring has-[textarea:focus-visible]:ring-[3px] has-[textarea:focus-visible]:ring-ring/20"
      >
        <Show when={att.items().length > 0}>
          <AttachChips att={att} />
        </Show>
        <textarea
          ref={(el) => (area = el)}
          rows={props.compact ? 1 : 2}
          maxLength={MAX_CHARS}
          aria-label={t("composer.label")}
          placeholder={agent.placeholder()}
          disabled={disabled()}
          readOnly={sending()}
          aria-busy={sending() || undefined}
          value={text()}
          onInput={(e) => setText(e.currentTarget.value)}
          onKeyDown={(e) => {
            // keyCode 229: Safari ends an IME composition with an Enter that is not marked isComposing.
            if (e.key !== "Enter" || e.shiftKey || e.isComposing || e.keyCode === 229) return;
            e.preventDefault();
            void submit();
          }}
          style={{ "max-height": `${MAX_HEIGHT}px` }}
          class={cn(
            "block w-full resize-none overflow-y-auto bg-transparent text-sm outline-none placeholder:text-muted-foreground disabled:cursor-not-allowed disabled:opacity-60",
            props.compact ? "px-3 pt-2.5 pb-1" : "min-h-14 px-4 pt-3.5 pb-1 text-[15px] leading-6",
          )}
        />
        <ComposerBar
          ws={props.ws}
          settings={settings()}
          onSettings={onSettings}
          compact={props.compact}
          disabled={disabled()}
          noAgents={noAgents()}
          hasText={!!text().trim()}
          busy={busy()}
          sending={sending()}
          onFiles={att.add}
          onStop={() => props.chatId && stop(props.chatId)}
          onMicText={insert}
          chat={chat}
          ensureChat={ensureChat}
        />
      </form>
      <Show when={!props.compact}>
        <ComposerContext
          ws={props.ws}
          settings={settings()}
          onSettings={onSettings}
          disabled={disabled()}
          noAgents={noAgents()}
          saved={!!chat()?.serverId}
        />
      </Show>
    </div>
  );
}
