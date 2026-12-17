import { produce } from "solid-js/store";
import type { AgentChatOut } from "~/api/gen/types.gen";
import { AUTO_AGENT } from "~/lib/agents/consts";
import { drop, fresh, gone, setState, state } from "./state";
import type { Chat, ChatMsg } from "./types";

/** The server's chat fields, as the store keeps them. */
const fromServer = (o: AgentChatOut) => ({
  serverId: o.id,
  number: o.number,
  title: o.title,
  agent_key: o.agent_key || AUTO_AGENT, // none yet (R89): the server picks on the next message
  model: o.model,
  effort: o.effort,
  skills: [...o.skills],
  approval: o.approval,
  scope: Object.fromEntries(Object.entries(o.scope).filter(([, v]) => !!v)),
  pinned: o.pinned,
  issue: o.issue ? { identifier: o.issue.identifier, title: o.issue.title } : null,
  task: o.task ? { identifier: o.task.identifier, title: o.task.title } : null,
  project: o.project ? { id: o.project.id, name: o.project.name, slug: o.project.slug } : null,
  updated_at: Date.parse(o.updated_at),
});

/** The local chat behind a server id, in any workspace. */
const bySid = (sid: string) => Object.values(state.chats).find((c) => c.serverId === sid || c.id === sid);

/**
 * When a chat (by server id) or a workspace's pin order (`pins:<ws>`) last changed on its own: a frame, a write
 * here, a chat read by number. A list read that started before that keeps them: its copy is older.
 */
let seq = 0;
const touched = new Map<string, number>();
const newer = (key: string, since: number | undefined) =>
  since !== undefined && (touched.get(key) ?? -1) > since;

/** The pinned chats of a list read, in their order. */
const pinOrder = (list: AgentChatOut[]) =>
  list
    .filter((o) => o.pinned)
    .toSorted((a, b) => (a.pin_order ?? 0) - (b.pin_order ?? 0))
    .map((o) => o.id);

/**
 * The turns of a chat whose history was not loaded yet that the server never saved: no run (refused, or cut off
 * before it started). Everything else the server's copy has.
 */
const unsaved = (l: ChatMsg[]) => {
  const turns: ChatMsg[][] = [];
  for (const m of l) {
    if (m.who === "me" || !turns.length) turns.push([m]);
    else turns.at(-1)!.push(m);
  }
  return turns.filter((x) => x.every((m) => !m.runId)).flat();
};

/** What the server says about chats, into the store (lib/chat/sync.ts, send.ts and remote.ts call these). */
export const chatMerge = {
  /** Now, for `list`: take it when the list request starts. */
  mark: () => seq,
  touch: (key: string) => void touched.set(key, ++seq),
  /**
   * Insert or refresh a chat from the server; it keeps its local key and, while a reply streams, its messages.
   * Not for a chat deleted here (false), nor, from a list read (`since`), for one that changed after it started.
   */
  upsert(ws: string, o: AgentChatOut, messages?: ChatMsg[], since?: number): boolean {
    if (gone.has(o.id) || newer(o.id, since)) return false;
    const old = bySid(o.id);
    const id = old?.id ?? o.id;
    const server = fromServer(o);
    const chat: Chat = {
      ...fresh(),
      ...old,
      ...server,
      id,
      ws: old?.ws ?? ws,
      busy: old?.busy ?? false,
      messages: old?.busy || !messages ? (old?.messages ?? []) : messages,
      loaded: (old?.loaded ?? false) || !!messages,
      // The server's ref has no id; keep the one a chat started here knows.
      issue: server.issue && { ...old?.issue, ...server.issue },
      task: server.task && { ...old?.task, ...server.task },
    };
    if (since === undefined) {
      chatMerge.touch(o.id);
      if ((old?.pinned ?? false) !== o.pinned) chatMerge.touch(`pins:${chat.ws}`);
    }
    setState(
      produce((s) => {
        s.chats[id] = chat;
        const has = s.pins.includes(id);
        if (o.pinned && !has) s.pins.push(id);
        if (!o.pinned && has) s.pins = s.pins.filter((x) => x !== id);
      }),
    );
    return true;
  },
  /**
   * A list read of a workspace: its chats and pin order, and the saved chats it no longer has go (not one with a
   * reply streaming, nor one that changed since the read started). Not `complete` (the server's page was full):
   * only chats at least as recent as its oldest one can be known gone.
   */
  list(ws: string, list: AgentChatOut[], since: number, complete: boolean) {
    for (const o of list) chatMerge.upsert(ws, o, undefined, since);
    const have = new Set(list.map((o) => o.id));
    const recent = list.filter((o) => !o.pinned).map((o) => Date.parse(o.updated_at));
    const oldest = complete ? -Infinity : Math.min(...recent);
    const lost = Object.values(state.chats).filter(
      (c) =>
        c.ws === ws &&
        c.serverId &&
        !have.has(c.serverId) &&
        !c.busy &&
        !newer(c.serverId, since) &&
        c.updated_at >= oldest,
    );
    setState(
      produce((s) => {
        for (const c of lost) drop(s, c.id);
        // The list loads again: a chat number whose read failed may be read again.
        for (const k of Object.keys(s.numbers))
          if (k.startsWith(`${ws}:`) && s.numbers[k] === "error") delete s.numbers[k];
      }),
    );
    if (!newer(`pins:${ws}`, since)) chatMerge.setPinOrder(ws, pinOrder(list));
  },
  /** The server's pinned order for a workspace: each of its chats is pinned exactly when it is in that order. */
  setPinOrder(ws: string, serverIds: string[]) {
    const ids = serverIds.map((sid) => bySid(sid)?.id).filter((x): x is string => !!x);
    const on = new Set(ids);
    setState(
      produce((s) => {
        s.pins = [...s.pins.filter((x) => s.chats[x]?.ws !== ws), ...ids];
        for (const c of Object.values(s.chats))
          if (c.ws === ws && c.pinned !== on.has(c.id)) c.pinned = on.has(c.id);
      }),
    );
  },
  /** The `started` frame named a new chat: keep the local key, take the server's id, number and title. */
  adopt(id: string, ref: { id: string; number: number; title: string }) {
    chatMerge.touch(ref.id);
    setState(
      produce((s) => {
        const twin = Object.values(s.chats).find(
          (c) => c.id !== id && (c.serverId === ref.id || c.id === ref.id),
        );
        if (twin) drop(s, twin.id); // a realtime `created` frame got here first
        const c = s.chats[id];
        if (!c) return;
        c.serverId = ref.id;
        c.number = ref.number;
        if (ref.title) c.title = ref.title;
      }),
    );
  },
  /** A chat's history from the server; turns sent here before it loaded that the server never saved stay. */
  messages(id: string, rows: ChatMsg[]) {
    const c = state.chats[id];
    if (!c) return;
    const kept = c.loaded ? [] : unsaved(c.messages);
    setState("chats", id, (x) => ({ ...x, messages: [...rows, ...kept], loaded: true }));
  },
  /** Forget a chat locally, by its local or server id (the server deleted it, or no longer has it). */
  forget(idOrSid: string) {
    const c = state.chats[idOrSid] ?? bySid(idOrSid);
    if (c) setState(produce((s) => drop(s, c.id)));
  },
};
