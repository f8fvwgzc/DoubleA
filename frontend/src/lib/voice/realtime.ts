import { ApiError } from "~/api/client";
import { t } from "~/i18n";
import { send, stop as stopReply } from "~/lib/chat/send";
import { openMic, stopTracks, voicePost, VoiceError } from "./recorder";

/**
 * Live voice (R82): OpenAI `gpt-realtime-2.1` (work-svc picks the model) talks with the person over WebRTC and hands every lookup or
 * action to the chat's DoubleA agent through one tool, `ask_agent`, so Cedar, approvals and run history
 * still apply. work-svc mints the session; the browser only ever holds its short-lived client secret.
 */

/** Realtime API events this module reads and writes. Adjust here when OpenAI renames one. */
export const EV = {
  toolCall: "response.function_call_arguments.done",
  speechStarted: "input_audio_buffer.speech_started",
  speakingStarted: "output_audio_buffer.started",
  speakingStopped: "output_audio_buffer.stopped",
  speakingCleared: "output_audio_buffer.cleared",
  responseCreated: "response.created",
  responseDone: "response.done",
  error: "error",
  itemCreate: "conversation.item.create",
  responseCreate: "response.create",
} as const;
const ASK_AGENT = "ask_agent";
const BUSY = "conversation_already_has_active_response"; // response.create refused: one runs already
const CALLS_URL = "https://api.openai.com/v1/realtime/calls"; // when work-svc names none (`calls_url`)

export type LiveState = "connecting" | "listening" | "working" | "speaking";

export type LiveOptions = {
  chatId: string; // the chat in the store: the `ask_agent` turns go to it
  /** Its id in work-svc, once saved: the session is made for that chat (null: a chat not sent yet). */
  serverChatId?: string | null;
  agentKey: string;
  onState: (s: LiveState) => void;
  /** Errors the session reports while it runs (it keeps running unless onEnd follows). */
  onError: (e: unknown) => void;
  /** A connected session ended: stop(), a dropped line or `signal`. Not called if startLive rejects. */
  onEnd?: () => void;
  signal?: AbortSignal; // abort while connecting: startLive rejects with an AbortError, all released
};

export type LiveSession = { stop(): void };

/** POST /agentic/voice/realtime (R82). `client_secret` may come as OpenAI's `{ value }` object too. Its
 * expiry only bounds opening the call: a connected session runs on until it is ended or drops. */
type Minted = { client_secret: string | { value: string }; model?: string; calls_url?: string };

/** The fields of a server event that DoubleA reads; everything else is ignored. */
type ServerEvent = {
  type?: string;
  name?: string;
  call_id?: string;
  arguments?: string;
  error?: { message?: string; code?: string };
};

const aborted = () => new DOMException("Aborted", "AbortError");

export async function startLive(o: LiveOptions): Promise<LiveSession> {
  if (typeof RTCPeerConnection === "undefined")
    throw new VoiceError(t("voice.errors.unsupported"), "unsupported");
  if (o.signal?.aborted) throw aborted();
  const pc = new RTCPeerConnection();
  const audio = Object.assign(new Audio(), { autoplay: true });
  let mic: MediaStream | undefined;
  let dc: RTCDataChannel | undefined;
  let stopped = false;
  let working = 0; // ask_agent calls still running
  let speaking = false; // the model's audio is playing (response.done comes before it ends)
  let responding = false; // a response runs (server VAD starts them too): a response.create would be refused
  let queued = false; // the agent's answer waits for response.done to ask the model for its response
  let ready = false; // connected: from here on, ending calls onEnd
  const stop = () => {
    if (mic) stopTracks(mic); // even when ended already: a mic granted after End is released too
    if (stopped) return;
    stopped = true;
    o.signal?.removeEventListener("abort", stop);
    if (working) stopReply(o.chatId); // the voice turn's reply stops streaming with the call
    dc?.close();
    pc.close();
    audio.pause();
    audio.srcObject = null;
    if (ready) o.onEnd?.();
  };
  /** The line dropped: end on our side and tell the person. */
  const dropped = () => {
    if (stopped) return;
    stop();
    o.onError(new VoiceError(t("voice.errors.dropped"), "connection"));
  };
  const out = (event: object) => {
    if (!stopped && dc?.readyState === "open") dc.send(JSON.stringify(event));
  };

  /** The model asked the DoubleA agent: run it as a chat turn, then give the model the answer. */
  const askAgent = async (callId: string, args: string | undefined) => {
    let request = "";
    try {
      request = String(JSON.parse(args || "{}").request ?? "").trim();
    } catch {
      // malformed arguments: answered as an error below
    }
    working += 1;
    o.onState("working");
    const r = request ? await send(o.chatId, request) : { ok: false, text: "no request given" };
    working -= 1;
    // Model-facing, not shown to the person: send() gives no text when another reply is still streaming.
    const output = r.ok ? r.text : `Error: ${r.text || "the chat is busy; try again soon"}`;
    out({ type: EV.itemCreate, item: { type: "function_call_output", call_id: callId, output } });
    if (responding) queued = true;
    else out({ type: EV.responseCreate });
  };
  const onEvent = (raw: unknown) => {
    let e: ServerEvent;
    try {
      e = JSON.parse(String(raw)) as ServerEvent;
    } catch {
      return;
    }
    if (stopped) return;
    const idle = () => o.onState(working ? "working" : "listening");
    if (e.type === EV.speechStarted) {
      speaking = false; // the person talks over the model: its audio is cut
      o.onState("listening");
    } else if (e.type === EV.speakingStarted) {
      speaking = true;
      o.onState("speaking");
    } else if (e.type === EV.speakingStopped || e.type === EV.speakingCleared) {
      speaking = false;
      idle();
    } else if (e.type === EV.responseCreated) responding = true;
    else if (e.type === EV.responseDone) {
      if (queued) out({ type: EV.responseCreate }); // the agent's answer waited for this response
      responding = queued = false;
      if (!speaking) idle();
    } else if (e.type === EV.error && e.error?.code === BUSY) queued = true;
    else if (e.type === EV.error)
      o.onError(new VoiceError(e.error?.message || t("voice.errors.live"), "connection"));
    // `name` is not always on this event; the session has one tool, so a call without it is ask_agent.
    else if (e.type === EV.toolCall && (!e.name || e.name === ASK_AGENT) && e.call_id)
      void askAgent(e.call_id, e.arguments);
  };

  o.signal?.addEventListener("abort", stop, { once: true });
  /** After every await: give up if the call was ended meanwhile. */
  const check = () => {
    if (stopped) throw aborted();
  };
  try {
    o.onState("connecting");
    const minted = await voicePost<Minted>("/api/v1/agentic/voice/realtime", {
      signal: o.signal,
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ agent_key: o.agentKey, chat_id: o.serverChatId ?? null }),
    });
    check();
    const secret =
      typeof minted.client_secret === "string" ? minted.client_secret : minted.client_secret?.value;
    if (!secret) throw new VoiceError(t("voice.errors.connect"), "connection");

    pc.addEventListener("track", (e) => void (audio.srcObject = e.streams[0]));
    mic = await openMic(); // ended while the browser asked for it: check() throws, stop() releases it
    check();
    for (const track of mic.getAudioTracks()) pc.addTrack(track, mic);
    dc = pc.createDataChannel("oai-events");
    dc.addEventListener("open", () => o.onState("listening"));
    dc.addEventListener("message", (m) => onEvent(m.data));
    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "failed" || pc.connectionState === "closed") dropped();
    });
    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    check();
    // Plain fetch, not authFetch: OpenAI gets the ephemeral secret and nothing of the DoubleA session.
    const answer = await fetch(minted.calls_url || CALLS_URL, {
      method: "POST",
      signal: o.signal,
      body: offer.sdp,
      headers: { Authorization: `Bearer ${secret}`, "Content-Type": "application/sdp" },
    });
    if (!answer.ok) throw new VoiceError(t("voice.errors.connect"), "connection");
    const sdp = await answer.text();
    check();
    await pc.setRemoteDescription({ type: "answer", sdp });
    check();
  } catch (e) {
    const wasStopped = stopped;
    stop();
    if (wasStopped || (e as Error).name === "AbortError") throw aborted();
    // Ours (VoiceError, ApiError from work-svc) as they are; WebRTC and OpenAI failures as one line.
    throw e instanceof VoiceError || e instanceof ApiError
      ? e
      : new VoiceError(t("voice.errors.connect"), "connection");
  }
  ready = true;
  return { stop };
}
