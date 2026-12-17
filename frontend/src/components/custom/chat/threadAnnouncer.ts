import { createEffect, createSignal, on, onCleanup } from "solid-js";
import { t } from "~/i18n";
import type { Chat, ChatMsg } from "~/lib/chat/types";
import { deployLine } from "./ChatMessage";

/** What screen readers hear of a message that arrives on its own: an approval card, an error, a note. */
const spoken = (m: ChatMsg) =>
  m.who === "approval" ? t("thread.approval.announce", m.text || (m.approval?.tool ?? "")) : m.text;

/**
 * One polite announcer per thread (R82). The log is aria-busy while a reply streams, so the reply is read
 * once, whole, when it ends; "The agent is thinking" when it starts; the reply's OCE line ("Starting …",
 * "Waiting for a free agent slot…", R90) when it appears or changes; approval cards, errors and notes
 * ("Stopped.") as they arrive. A history that loads, or another chat, is nothing new and is not read.
 */
export function createAnnouncer(chat: () => Chat) {
  const [said, setSaid] = createSignal("");
  let timer: ReturnType<typeof setTimeout> | undefined;
  const say = (text: string) => {
    clearTimeout(timer);
    setSaid(""); // the same words twice are read again
    if (text) timer = setTimeout(() => setSaid(text), 50);
  };
  onCleanup(() => clearTimeout(timer));
  createEffect(
    on(
      () => [chat().id, chat().busy, chat().messages.length, chat().loaded] as const,
      ([id, busy, len, loaded], prev) => {
        if (!prev || prev[0] !== id || prev[3] !== loaded || len - prev[2] > 2) return;
        if (busy && !prev[1]) return say(t("thread.thinking"));
        const msgs = chat().messages;
        const last = msgs.at(-1);
        if (len > prev[2] && last && last.who !== "me" && last.who !== "agent") return say(spoken(last));
        if (!prev[1] || busy || last?.who !== "agent") return;
        const mine = msgs.findLastIndex((m) => m.who === "me");
        const reply = msgs.slice(mine + 1).filter((m) => m.who === "agent" && m.text);
        say(reply.map((m) => m.text).join("\n"));
      },
    ),
  );
  createEffect(
    on(
      () => {
        const d = chat().busy ? chat().messages.at(-1)?.deploying : undefined;
        return [chat().id, d ? deployLine(d) : ""] as const;
      },
      ([id, line], prev) => {
        if (prev && prev[0] === id && line && line !== prev[1]) say(line);
      },
    ),
  );
  return said;
}
