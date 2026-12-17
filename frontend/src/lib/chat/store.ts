import { produce, unwrap } from "solid-js/store";
import type { AgentChatPatch } from "~/api/gen/types.gen";
import { AUTO_AGENT } from "~/lib/agents/consts";
import { chatMerge } from "./merge";
import { deleteChat, patchChat, putPins } from "./remote";
import { drop, fresh, setState, state, type ListState, type NumberState } from "./state";
import type { Chat, ChatMsg, ChatRef, ChatSettings } from "./types";

/**
 * The person's chats (R82), shared by the Agent page, the side panel and live voice. work-svc saves them
 * (/agentic/agent-chats); this store is the screen's copy: lib/chat/sync.ts fills it (through merge.ts), and
 * every change here is shown at once and then sent (remote.ts). A new chat stays local ("new-…") until its first
 * reply starts; until then it cannot be renamed, pinned or moved (the server would not know it).
 */

export type NewChat = {
  ws: string;
  settings?: Partial<ChatSettings>;
  issue?: ChatRef | null;
  task?: ChatRef | null;
  project?: Chat["project"];
};

const ofWs = (ws: string) => Object.values(state.chats).filter((c) => c.ws === ws);
const pinOrder = (ws: string) =>
  state.pins
    .map((id) => state.chats[id])
    .filter((c) => c?.ws === ws && c.serverId)
    .map((c) => c.serverId!);

export const chatStore = {
  /** Pinned chats of a workspace, in the order the person dragged them. */
  pinned: (ws: string) => state.pins.map((id) => state.chats[id]).filter((c) => c?.ws === ws),
  /** The other chats of a workspace, newest first. */
  recent: (ws: string) =>
    ofWs(ws)
      .filter((c) => !c.pinned)
      .toSorted((a, b) => b.updated_at - a.updated_at),
  get: (id: string | undefined): Chat | undefined => (id ? state.chats[id] : undefined),
  byNumber: (ws: string, n: number | undefined) => (n ? ofWs(ws).find((c) => c.number === n) : undefined),
  numberState: (ws: string, n: number) => state.numbers[`${ws}:${n}`],
  listState: (ws: string): ListState | undefined => state.lists[ws],

  /** Settings for the next new chat in a workspace (the empty Agent page and a new side-panel chat start here). */
  draft: (ws: string): ChatSettings => state.drafts[ws] ?? fresh(),
  setDraft: (ws: string, patch: Partial<ChatSettings>) =>
    setState("drafts", ws, (d) => ({ ...(d ?? fresh()), ...patch })),

  /** A local chat; work-svc creates it on its first message (send.ts), and `adopt` gives it its id and number. */
  create(c: NewChat): Chat {
    const d = chatStore.draft(c.ws);
    const chat: Chat = {
      ...d,
      skills: [...d.skills],
      scope: { ...d.scope },
      ...c.settings,
      id: `new-${crypto.randomUUID()}`,
      number: 0,
      ws: c.ws,
      title: "",
      pinned: false,
      issue: c.issue ?? null,
      task: c.task ?? null,
      project: c.project ?? null,
      messages: [],
      busy: false,
      loaded: true,
      updated_at: Date.now(),
    };
    setState("chats", chat.id, chat);
    return state.chats[chat.id];
  },
  /**
   * A new chat keeps them locally and sends them with its first message (send.ts saves later changes).
   * "Automatic" (AUTO_AGENT) stays local: the server keeps the chat's agent, and refuses an empty key.
   */
  setSettings(id: string, patch: Partial<ChatSettings>) {
    const c = state.chats[id];
    if (!c) return;
    setState("chats", id, (x) => ({ ...x, ...patch }));
    const { agent_key, ...rest } = patch;
    const body = agent_key === AUTO_AGENT ? rest : patch;
    if (!c.serverId || !Object.keys(body).length) return;
    chatMerge.touch(c.serverId);
    patchChat(c.ws, c.serverId, body as AgentChatPatch);
  },
  /** The agent the server picked for an "Automatic" chat (`started`, R89): local only, the server saved it. */
  pickedAgent(id: string, agentKey: string) {
    if (state.chats[id]?.agent_key === AUTO_AGENT) setState("chats", id, "agent_key", agentKey);
  },
  rename(id: string, title: string) {
    const c = state.chats[id];
    const v = title.trim().slice(0, 200);
    if (!c?.serverId || !v) return;
    setState("chats", id, "title", v);
    chatMerge.touch(c.serverId);
    patchChat(c.ws, c.serverId, { title: v });
  },
  setPinned(id: string, on: boolean) {
    const c = state.chats[id];
    if (!c?.serverId || c.pinned === on) return;
    setState(
      produce((s) => {
        s.chats[id].pinned = on;
        s.pins = on ? [...s.pins, id] : s.pins.filter((x) => x !== id);
      }),
    );
    chatMerge.touch(c.serverId);
    chatMerge.touch(`pins:${c.ws}`);
    patchChat(c.ws, c.serverId, { pinned: on });
  },
  /** After a drag and drop: the pinned ids in their new order (ids of other workspaces keep their place). */
  reorderPins(ids: string[]) {
    const saved = ids.filter((x) => state.chats[x]?.serverId);
    const ws = state.chats[saved[0]]?.ws;
    if (!ws) return;
    const moved = new Set(saved);
    setState("pins", (p) => [
      ...p.filter((x) => !moved.has(x)),
      ...saved.filter((x) => state.chats[x]?.pinned),
    ]);
    putPins(ws, pinOrder(ws));
  },
  remove(id: string) {
    const c = state.chats[id];
    if (!c) return;
    const pinAt = state.pins.indexOf(id);
    const chat = unwrap(c);
    setState(produce((s) => drop(s, id)));
    // A new chat whose first reply has not started is deleted on the server once it is saved (send.ts).
    if (chat.serverId) deleteChat(chat.serverId, { chat, pinAt });
  },

  // ---- used by sync.ts and send.ts ----
  setList: (ws: string, v: ListState | undefined) => setState("lists", ws, v),
  setNumber: (ws: string, n: number, v: NumberState | undefined) => setState("numbers", `${ws}:${n}`, v),
  setMessages: (id: string, messages: ChatMsg[]) => chatMerge.messages(id, messages),
  /** Forget a chat locally only (the server deleted it, or it is no longer readable). */
  forget: (id: string) => setState(produce((s) => drop(s, id))),

  append(id: string, m: Omit<ChatMsg, "id">) {
    if (!state.chats[id]) return;
    setState(
      produce((s) => {
        const c = s.chats[id];
        c.messages.push({ ...m, id: crypto.randomUUID() });
        if (!c.title && m.who === "me") c.title = m.text.trim().split("\n")[0].slice(0, 60);
        c.updated_at = Date.now();
      }),
    );
  },
  /** Change the reply being streamed (the last agent message); nothing if the last message is not one. */
  patchReply(id: string, f: (m: ChatMsg) => Partial<ChatMsg>) {
    const c = state.chats[id];
    const i = c ? c.messages.length - 1 : -1;
    if (i < 0 || c!.messages[i].who !== "agent") return;
    setState("chats", id, "messages", i, (m) => ({ ...m, ...f(m) }));
  },
  /**
   * Drop the empty reply bubble at the end. One that links to its run (`started` came first) stays unless
   * `evenLinked`: the approval card, the error row or an earlier reply links to the run already.
   */
  dropEmptyReply(id: string, evenLinked = false) {
    const last = state.chats[id]?.messages.at(-1);
    if (last?.who === "agent" && !last.text && (evenLinked || !last.runId))
      setState("chats", id, "messages", (l) => l.slice(0, -1));
  },
  setBusy: (id: string, on: boolean) => state.chats[id] && setState("chats", id, "busy", on),
};
