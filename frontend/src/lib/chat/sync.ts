import { createEffect, createRoot, untrack } from "solid-js";
import { createStore } from "solid-js/store";
import { ApiError, ok } from "~/api/client";
import * as sdk from "~/api/gen/sdk.gen";
import type { AgentChatMessageOut, AgentChatOut } from "~/api/gen/types.gen";
import { failed } from "~/api/mutations/feedback";
import { t } from "~/i18n";
import { onAgentChat, type AgentChatFrame } from "./events";
import { chatMerge } from "./merge";
import { stop } from "./send";
import { gone, state } from "./state";
import { chatStore } from "./store";
import type { ChatMsg } from "./types";

/** Reads of the saved chats (R82) into the store, and the realtime frames that keep a second tab current. */
const LIST_LIMIT = 200; // the server's maximum page; more chats than that load later, if ever needed

const WHO = { user: "me", agent: "agent", error: "error" } as const;
const toMsg = (m: AgentChatMessageOut): ChatMsg => ({
  id: m.id,
  who: WHO[m.role],
  text: m.text,
  runId: m.run_id ?? undefined,
  attachments: m.attachments.length ? m.attachments.map((a) => ({ id: a.id, name: a.name })) : undefined,
});
const status = (e: unknown) => (e instanceof ApiError ? e.status : undefined);

let stopFrames: (() => void) | undefined;
/** Per workspace: the list read under way (an older one's answer is dropped), and whether to read once more. */
const gens: Record<string, number> = {};
const again = new Set<string>();
/** Per chat: whether its last history read failed. */
const [historyFailed, setHistoryFailed] = createStore<Record<string, boolean>>({});
/** Per chat: the newest history read (an older one's answer is dropped). */
const reads = new Map<string, number>();
/** Read a chat's history again once no reply streams in it. */
const whenIdle = (id: string) =>
  createRoot((dispose) =>
    createEffect(() => {
      if (chatStore.get(id)?.busy) return;
      dispose();
      untrack(() => void chatSync.messages(id)); // untracked: the disposed effect must not subscribe again
    }),
  );

export const chatSync = {
  /**
   * The workspace's chats: once, then again only when `force`d (a realtime frame, a reconnect). A failed read
   * waits for that too, so it is not retried in a loop. Forced during a read, it reads once more after it.
   */
  async load(ws: string, force = false) {
    stopFrames ??= onAgentChat(frame);
    const now = chatStore.listState(ws);
    if (now === "loading") return void (force && again.add(ws));
    if (now && !force) return;
    const gen = (gens[ws] = (gens[ws] ?? 0) + 1);
    const since = chatMerge.mark();
    chatStore.setList(ws, "loading");
    try {
      const list = await ok(sdk.listAgentChats({ query: { limit: LIST_LIMIT } }));
      if (gens[ws] !== gen) return;
      chatMerge.list(ws, list, since, list.length < LIST_LIMIT);
      chatStore.setList(ws, "ready");
    } catch (e) {
      if (gens[ws] !== gen) return;
      chatStore.setList(ws, "error");
      if (!again.has(ws)) failed(t("chat.errors.load"), e);
    }
    if (again.delete(ws)) void chatSync.load(ws, true);
  },
  /**
   * /agent/<number> for a chat not in the list yet (an old link, another tab). Once per number: a chat the server
   * does not have ("missing") or a failed read ("error") is read again only when `force`d.
   */
  async byNumber(ws: string, n: number, force = false) {
    if (!Number.isInteger(n) || n < 1 || chatStore.byNumber(ws, n)) return;
    const now = chatStore.numberState(ws, n);
    if (now === "loading" || (now && !force)) return;
    chatStore.setNumber(ws, n, "loading");
    try {
      const c = await ok(sdk.getAgentChatByNumber({ path: { number: n } }));
      chatStore.setNumber(ws, n, chatMerge.upsert(ws, c, c.messages.map(toMsg)) ? undefined : "missing");
    } catch (e) {
      const known = status(e) === 404 || status(e) === 422; // 422: not a chat number
      chatStore.setNumber(ws, n, known ? "missing" : "error");
      if (!known) failed(t("chat.errors.load"), e);
    }
  },
  /** A chat's messages, the first time it is shown (and again once a reply sent meanwhile has ended). */
  /** The last history read of a chat failed (ChatThread offers to read it again). */
  historyFailed: (id: string) => !!historyFailed[id],
  async messages(id: string) {
    setHistoryFailed(id, false);
    const c = chatStore.get(id);
    if (!c?.serverId || c.loaded || c.busy) return;
    const n = (reads.get(id) ?? 0) + 1;
    reads.set(id, n);
    const rows = c.messages.length;
    try {
      const d = await ok(sdk.getAgentChat({ path: { chat_id: c.serverId } }));
      const now = chatStore.get(id);
      if (reads.get(id) !== n || !now || now.loaded) return;
      // A message was sent meanwhile, and this copy may lack it: read again once its reply has ended.
      if (now.busy || now.messages.length !== rows) return whenIdle(id);
      chatStore.setMessages(id, d.messages.map(toMsg));
    } catch (e) {
      if (reads.get(id) !== n) return;
      if (status(e) === 404) chatStore.forget(id);
      else {
        setHistoryFailed(id, true);
        failed(t("chat.errors.load"), e);
      }
    }
  },
};

/**
 * Another tab (or the server) changed a chat: apply it if this tab knows the chat, else read the list again.
 * Frames come on the person's own channel from every workspace, and only some name their chat: a frame this tab
 * cannot place reads the current workspace's list again and leaves the other workspaces' lists to read again
 * when they show. An `updated` frame carries no messages: a chat open in two tabs shows the other tab's turns
 * after a reload.
 */
function frame(ws: string, f: AgentChatFrame) {
  const known = f.id ? Object.values(state.chats).find((c) => c.serverId === f.id) : undefined;
  if (f.action === "deleted") {
    if (f.id) gone.add(f.id);
    if (!known) return;
    if (known.busy) stop(known.id); // its run stops too; the stream ends on its own
    if (known.number) chatStore.setNumber(known.ws, known.number, "missing");
    return chatStore.forget(known.id);
  }
  if (f.action === "updated")
    return void (known && f.data && chatMerge.upsert(known.ws, f.data as AgentChatOut));
  if (f.action === "created" && known) return;
  for (const other of Object.keys(state.lists))
    if (other !== ws && state.lists[other]) {
      gens[other] = (gens[other] ?? 0) + 1; // a read under way there answers for an old state
      again.delete(other);
      chatStore.setList(other, undefined);
    }
  if (chatStore.listState(ws)) void chatSync.load(ws, true);
}
