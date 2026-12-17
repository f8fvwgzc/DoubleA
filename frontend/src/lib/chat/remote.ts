import { produce } from "solid-js/store";
import { ApiError, ok } from "~/api/client";
import * as sdk from "~/api/gen/sdk.gen";
import type { AgentChatPatch } from "~/api/gen/types.gen";
import { failed } from "~/api/mutations/feedback";
import { t } from "~/i18n";
import { chatsStale } from "./events";
import { chatMerge } from "./merge";
import { gone, setState, state } from "./state";
import type { Chat } from "./types";

/**
 * Writes to the saved chats (R82, /agentic/agent-chats). The store changes itself first (optimistic) and calls
 * these. A failed write shows a toast and puts the server's state back: the chat is read again, a deleted chat
 * comes back where it was, the workspace's pin order is read again. A 404 means the chat is gone: it is forgotten.
 */
const status = (e: unknown) => (e instanceof ApiError ? e.status : undefined);
const report = (e: unknown) => failed(t("chat.errors.save"), e);

/** Server id → the newest PATCH sent: only its answer goes into the store (answers can come out of order). */
const latest = new Map<string, number>();

/** Read a chat again after a failed write. */
async function reread(ws: string, sid: string) {
  try {
    chatMerge.upsert(ws, await ok(sdk.getAgentChat({ path: { chat_id: sid } })));
  } catch (e) {
    if (status(e) === 404) chatMerge.forget(sid);
  }
}

/** Rename, pin or change the settings of a saved chat. */
export function patchChat(ws: string, sid: string, body: AgentChatPatch) {
  const n = (latest.get(sid) ?? 0) + 1;
  latest.set(sid, n);
  ok(sdk.updateAgentChat({ path: { chat_id: sid }, body })).then(
    (o) => latest.get(sid) === n && chatMerge.upsert(ws, o),
    (e) => {
      if (status(e) !== 404) report(e);
      void reread(ws, sid);
    },
  );
}

/** Pin order writes, one at a time, so they reach the server in the order they were made. */
let pinQueue: Promise<unknown> = Promise.resolve();

/** The full pinned order of a workspace; chats left out are unpinned. */
export function putPins(ws: string, sids: string[]) {
  chatMerge.touch(`pins:${ws}`);
  pinQueue = pinQueue.then(() =>
    ok(sdk.setAgentChatPins({ body: { ids: sids } })).then(
      () => chatMerge.touch(`pins:${ws}`), // a list read that began before this landed has the old order
      (e) => {
        report(e);
        chatsStale(ws);
      },
    ),
  );
}

/**
 * Delete a saved chat on the server; it is gone from the store at once, wherever it is. `undo` (a chat removed
 * from the list, with its place among the pins) puts it back when the server refuses.
 */
export function deleteChat(sid: string, undo?: { chat: Chat; pinAt: number }) {
  gone.add(sid);
  chatMerge.forget(sid);
  ok(sdk.deleteAgentChat({ path: { chat_id: sid } })).catch((e) => {
    if (status(e) === 404) return;
    report(e);
    gone.delete(sid);
    if (!undo || state.chats[undo.chat.id]) return;
    setState(
      produce((s) => {
        s.chats[undo.chat.id] = { ...undo.chat, busy: false }; // its reply, if any, was stopped
        if (undo.pinAt >= 0) s.pins.splice(Math.min(undo.pinAt, s.pins.length), 0, undo.chat.id);
      }),
    );
  });
}

/** Stop an agent run on the server (the chat's Stop). A run that already ended (409) or is gone is fine. */
export const stopRun = (runId: string) =>
  ok(sdk.controlRun({ path: { run_id: runId }, body: { action: "stop" } })).catch((e) => {
    const s = status(e);
    if (s !== 409 && s !== 404) failed(t("sync.failed.runAction"), e);
  });
