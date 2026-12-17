import { createEffect, createRoot, untrack } from "solid-js";
import { createStore, produce } from "solid-js/store";
import { t } from "~/i18n";
import { AUTO_AGENT } from "~/lib/agents/consts";
import { chatStore } from "~/lib/chat/store";
import type { Chat } from "~/lib/chat/types";
import { identity } from "~/stores/auth";
import { startLive, type LiveSession, type LiveState } from "./realtime";
import { VoiceError } from "./recorder";

/**
 * Live voice calls (R82), held here and not in a component, so a call outlives the buttons that show it:
 * the hand-off to the agent swaps the composer's Send/Stop slot, the first message moves the Agent page
 * from its home to the chat, the side panel closes. One call at a time (one microphone): starting one
 * ends the other. A call ends on End, when its chat is deleted or gets another agent, when the signed-in
 * person, role or workspace changes, and when the page goes away.
 */

type Call = { agent: string; who: string; state: LiveState };
const [calls, setCalls] = createStore<Record<string, Call>>({});
/** Not reactive: what end() hangs up. A line replaced or removed no longer reports state. */
const lines = new Map<string, { ctrl: AbortController; session?: LiveSession }>();

export const liveVoice = {
  /** The call's state in a chat, or null when none is on there. Reactive. */
  state: (chatId: string | undefined): LiveState | null => (chatId ? (calls[chatId]?.state ?? null) : null),
  /** The chat that has the call (one at a time), else undefined. Reactive. */
  active: (): string | undefined => Object.keys(calls)[0],

  /**
   * Start a call in a chat; `onError` hears what failed, while connecting or later. The chat needs a real agent
   * (voice/realtime takes no "Automatic"): LiveButton picks one first.
   */
  async start(chat: Chat, onError: (e: unknown) => void) {
    if (calls[chat.id]) return;
    if (chat.agent_key === AUTO_AGENT) return onError(new VoiceError(t("voice.errors.noAgent"), "agentGone"));
    for (const id of Object.keys(calls)) liveVoice.end(id);
    const line: { ctrl: AbortController; session?: LiveSession } = { ctrl: new AbortController() };
    const mine = () => lines.get(chat.id) === line;
    lines.set(chat.id, line);
    setCalls(chat.id, { agent: chat.agent_key, who: identity(), state: "connecting" });
    try {
      const s = await startLive({
        chatId: chat.id,
        serverChatId: chat.serverId,
        agentKey: chat.agent_key,
        signal: line.ctrl.signal,
        onState: (x) => mine() && setCalls(chat.id, "state", x),
        onError,
        onEnd: () => mine() && liveVoice.end(chat.id),
      });
      if (mine()) line.session = s;
      else s.stop();
    } catch (e) {
      if (!mine()) return; // ended while connecting: nothing to report
      liveVoice.end(chat.id);
      if (e instanceof VoiceError && e.kind === "chatGone") chatStore.forget(chat.id); // deleted elsewhere
      onError(e);
    }
  },

  end(chatId: string) {
    const line = lines.get(chatId);
    lines.delete(chatId);
    setCalls(produce((c) => void delete c[chatId]));
    line?.ctrl.abort();
    line?.session?.stop();
  },

  endAll: () => Object.keys(calls).forEach((id) => liveVoice.end(id)),
};

// The call belongs to one chat, its agent and the person signed in: any of them gone or changed ends it.
const dispose = createRoot((done) => {
  createEffect(() => {
    const who = identity();
    for (const [id, call] of Object.entries(calls)) {
      const chat = chatStore.get(id);
      if (!chat || chat.agent_key !== call.agent || call.who !== who) untrack(() => liveVoice.end(id));
    }
  });
  return done;
});

if (typeof window !== "undefined") window.addEventListener("pagehide", () => liveVoice.endAll());
import.meta.hot?.dispose(() => {
  liveVoice.endAll();
  dispose();
});
