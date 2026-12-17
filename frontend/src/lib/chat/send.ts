import { authFetch } from "~/api/client";
import { keys } from "~/api/keys";
import { oceKeys } from "~/api/queries/oce";
import { t } from "~/i18n";
import { AUTO_AGENT } from "~/lib/agents/consts";
import { queryClient } from "~/lib/persist";
import { sseText } from "~/lib/runs/stream";
import { readSse } from "~/lib/sse";
import { chatMerge } from "./merge";
import { deleteChat, stopRun } from "./remote";
import { chatStore } from "./store";
import type { ChatSettings, Deploying, PendingApproval } from "./types";

/**
 * Send one message in a chat and stream the agent's reply into it (POST /agentic/chat, SSE): `started`
 * ({agent, run_id, chat}) first, `deploying` while OCE starts the agent or waits for a slot (R90), then `delta`
 * text, `approval` while approval is "ask" (R82), and `done` or `error`. The model and effort are the agent's
 * (R90): the chat's stored ones are not sent.
 * A chat not saved yet goes without `chat_id`: work-svc creates it, and `started.chat` gives its id and number.
 * "Automatic" (AUTO_AGENT) goes without `agent_key`: the server picks (R89), `started.agent` names it, and 409
 * means the workspace has no agent.
 * Typed chat, the side panel and live voice (the `ask_agent` tool) all go through here.
 */
type Stream = { ctl: AbortController; runId?: string; halt?: boolean };
/** How long Stop waits for a new chat's `started` before it cuts the request off anyway. */
const STOP_WAIT = 10_000;
const streams = new Map<string, Stream>();

/** End a stream for good: the run stops on the server too (closing the stream alone leaves it running). */
const halt = (s: Stream) => {
  if (s.runId) void stopRun(s.runId);
  s.ctl.abort();
};

/**
 * Stop the reply streaming in a chat (Stop, switching agent, deleting the chat, leaving live voice). Before
 * `started` names the run (and a new chat), the request goes on until it does, then stops: the server creates the
 * chat and starts the run before it answers, so cutting it off earlier would leave both behind.
 */
export function stop(chatId: string) {
  const s = streams.get(chatId);
  if (!s) return void chatStore.setBusy(chatId, false);
  s.halt = true;
  if (s.runId) return halt(s);
  // The server has not answered: wait for `started` a while, then give up on it (a chat may be left behind).
  setTimeout(() => streams.get(chatId) === s && !s.runId && s.ctl.abort(), STOP_WAIT);
}

export type Reply = { ok: boolean; text: string; runId?: string };

const SETTINGS = ["agent_key", "model", "effort", "skills", "approval", "scope"] as const;
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** A new chat was just saved: settings changed while its first message was on the way go to the server too. */
function saveLater(chatId: string, sent: ChatSettings) {
  const c = chatStore.get(chatId);
  if (!c) return;
  const changed = SETTINGS.filter((k) => !same(c[k], sent[k]));
  if (changed.length)
    chatStore.setSettings(chatId, Object.fromEntries(changed.map((k) => [k, c[k]])) as Partial<ChatSettings>);
}

export async function send(
  chatId: string,
  message: string,
  attachments: { id: string; name: string }[] = [],
): Promise<Reply> {
  const chat = chatStore.get(chatId);
  const text = message.trim();
  if (!chat || !text || chat.busy) return { ok: false, text: "" };
  const saved = !!chat.serverId;
  const sent: ChatSettings = {
    agent_key: chat.agent_key,
    model: chat.model,
    effort: chat.effort,
    skills: [...chat.skills],
    approval: chat.approval,
    scope: { ...chat.scope },
  };
  chatStore.setBusy(chatId, true);
  chatStore.append(chatId, { who: "me", text, attachments: attachments.length ? attachments : undefined });
  chatStore.append(chatId, { who: "agent", text: "" });
  const mine: Stream = { ctl: new AbortController() };
  streams.set(chatId, mine);
  const signal = mine.ctl.signal;
  let reply = "";
  let tail: string | undefined; // text since the last approval card (undefined: no card yet)
  let runId: string | undefined;
  let oce = false; // the agent's OCE state changed (it started, or a run ended): read it again at the end
  const reOce = () => void queryClient.invalidateQueries({ queryKey: oceKeys.status(chat.ws) });
  /** The person pressed Stop (or left live voice): say so, so a cut-off reply does not look finished. */
  const stopped = (): Reply => {
    chatStore.dropEmptyReply(chatId, true); // the note below links to the run
    chatStore.append(chatId, { who: "note", text: t("chat.stoppedByYou"), runId });
    return { ok: false, text: reply, runId };
  };
  const fail = (err: string): Reply => {
    if (mine.halt) return stopped();
    chatStore.dropEmptyReply(chatId, true); // the error row links to the run
    chatStore.append(chatId, { who: "error", text: err, runId });
    return { ok: false, text: err, runId };
  };
  try {
    const r = await authFetch("/api/v1/agentic/chat", {
      method: "POST",
      signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        chat_id: chat.serverId ?? null,
        ...(sent.agent_key === AUTO_AGENT ? {} : { agent_key: sent.agent_key }),
        message: text,
        // What a new chat is about. Left out for a saved chat: it keeps what it was started with (a null clears it).
        ...(saved ? {} : { issue_id: chat.issue?.id ?? null, task_id: chat.task?.id ?? null }),
        skills: sent.skills,
        approval: sent.approval,
        scope: sent.scope,
        attachment_ids: attachments.map((a) => a.id),
      }),
    });
    // No agent at all (409), or one that is gone (404): the agents list reads again (NoAgents, or the fallback).
    if (r.status === 409 || r.status === 404)
      void queryClient.invalidateQueries({ queryKey: keys.agents(chat.ws) });
    if (!r.ok || !r.body) return fail(sseText(await r.text()) || t("chat.errors.failed", r.status));
    for await (const m of readSse(r.body)) {
      if (signal.aborted) return stopped();
      const data = m.data ? JSON.parse(m.data) : null;
      if (m.event === "started") {
        runId = mine.runId = data?.run_id ?? runId;
        const ref = data?.chat as { id: string; number: number; title: string } | null | undefined;
        if (!chatStore.get(chatId)) {
          // Deleted while the request was on the way: a chat it just created goes too.
          if (ref && !saved) deleteChat(ref.id);
          halt(mine);
          return stopped();
        }
        if (ref && !saved) {
          chatMerge.adopt(chatId, ref);
          saveLater(chatId, sent);
        }
        if (typeof data?.agent === "string" && data.agent) chatStore.pickedAgent(chatId, data.agent);
        chatStore.patchReply(chatId, () => ({ runId }));
      } else if (!chatStore.get(chatId)) mine.halt = true; // deleted meanwhile (here or in another tab)
      if (mine.halt) {
        halt(mine);
        return stopped();
      }
      if (m.event === "done") {
        runId = data?.run_id ?? runId;
        oce = true;
        chatStore.patchReply(chatId, () => ({ runId, deploying: undefined }));
      }
      if (m.event === "deploying") {
        const reason: Deploying["reason"] = data?.reason === "waiting" ? "waiting" : "starting";
        chatStore.patchReply(chatId, () => ({
          deploying: { name: String(data?.name || data?.agent_key || ""), reason },
        }));
        oce = true;
        reOce(); // "deploying" now: the agents list polls until it runs
      }
      if (m.event === "delta") {
        reply += data;
        if (tail !== undefined) tail += data;
        chatStore.patchReply(chatId, (x) => ({ text: x.text + data, deploying: undefined }));
      }
      if (m.event === "approval") {
        const a = data as PendingApproval;
        chatStore.dropEmptyReply(chatId, true); // the card links to the run
        tail = "";
        chatStore.append(chatId, { who: "approval", text: a.summary, runId: a.run_id, approval: a });
        chatStore.append(chatId, { who: "agent", text: "", runId: a.run_id }); // the reply goes on after it
      }
      if (m.event === "error") return fail(sseText(m.data));
      if (m.event === "done") {
        if (tail === "") chatStore.dropEmptyReply(chatId, true); // nothing more said after the approval card
        return { ok: true, text: reply, runId };
      }
    }
    return signal.aborted ? stopped() : fail(t("chat.errors.stopped"));
  } catch (err) {
    return signal.aborted ? stopped() : fail((err as Error).message);
  } finally {
    if (oce) reOce();
    if (streams.get(chatId) === mine) {
      streams.delete(chatId);
      chatStore.setBusy(chatId, false);
    }
  }
}
