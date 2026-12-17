import { useNavigate } from "@solidjs/router";
import { ApiError, authFetch } from "~/api/client";
import { failed } from "~/api/mutations/feedback";
import { lang, t } from "~/i18n";
import { sseText } from "~/lib/runs/stream";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";

/**
 * Voice notes (R82): record the microphone in the browser, then work-svc transcribes the clip with OpenAI
 * `gpt-transcribe` through the workspace key. The browser never sees the OpenAI key.
 */

/** A voice note stops by itself after this long. */
export const MAX_NOTE_MS = 5 * 60_000;

type Kind = "permission" | "unsupported" | "unavailable" | "config" | "connection" | "chatGone" | "agentGone";

/** A voice failure with a message for the person (translated, or the server's own words for a 400). */
export class VoiceError extends Error {
  constructor(
    message: string,
    public kind: Kind,
  ) {
    super(message);
  }
}

/** Tell the person why voice failed. A 400 (OpenAI not configured) offers the settings page when given. */
export function reportVoiceError(title: string, e: unknown, openSettings?: () => void) {
  if ((e as Error | null)?.name === "AbortError") return;
  if (!(e instanceof VoiceError)) return void failed(title, e);
  const action =
    e.kind === "config" && openSettings
      ? { label: t("voice.errors.openSettings"), run: openSettings }
      : undefined;
  toast.error(title, { description: e.message, action });
}

/** reportVoiceError for a component: the settings link goes to /organization for those who can change it. */
export function useVoiceReport(titleKey: "voice.errors.noteFailed" | "voice.errors.liveFailed") {
  const s = useSession();
  const nav = useNavigate();
  return (e: unknown) =>
    reportVoiceError(t(titleKey), e, s.can("settings.manage") ? () => nav("/organization") : undefined);
}

/**
 * POST to an R82 voice route of work-svc (not in the generated SDK yet). A 404/405 from the router itself
 * (FastAPI's own detail, or no JSON): this server has no voice routes. A 404 from the route: the chat (deleted
 * in another tab) or its agent is gone. 400: the server says why (OpenAI is not configured). Other failures:
 * an ApiError for the toast.
 */
export async function voicePost<T>(path: string, init: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await authFetch(path, { ...init, method: "POST" });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError((e as Error).message); // no status: the toast says network or offline
  }
  if (r.ok) return (await r.json()) as T;
  const body = await r.text().catch(() => "");
  const detail = sseText(body);
  const noRoute = detail === body || detail === "Not Found" || detail === "Method Not Allowed";
  if ((r.status === 404 || r.status === 405) && noRoute)
    throw new VoiceError(t("voice.errors.unavailable"), "unavailable");
  if (r.status === 404 && detail === "chat not found")
    throw new VoiceError(t("voice.errors.chatGone"), "chatGone");
  if (r.status === 404 && detail.startsWith("agent "))
    throw new VoiceError(t("voice.errors.agentGone"), "agentGone");
  if (r.status === 400 && detail) throw new VoiceError(detail, "config");
  throw new ApiError(detail, r.status);
}

/** The microphone, or a VoiceError that says why not (permission, no device, insecure page). */
export async function openMic(): Promise<MediaStream> {
  if (!navigator.mediaDevices?.getUserMedia)
    throw new VoiceError(t("voice.errors.unsupported"), "unsupported");
  try {
    return await navigator.mediaDevices.getUserMedia({ audio: true });
  } catch (e) {
    const name = (e as DOMException).name;
    if (name === "NotAllowedError" || name === "SecurityError")
      throw new VoiceError(t("voice.errors.permission"), "permission");
    if (name === "NotFoundError" || name === "OverconstrainedError")
      throw new VoiceError(t("voice.errors.noMic"), "unsupported");
    throw new VoiceError(t("voice.errors.micBusy"), "unsupported");
  }
}

export const stopTracks = (s: MediaStream) => s.getTracks().forEach((x) => x.stop());

/** Opus in WebM (Chrome, Firefox), else Opus in Ogg, else AAC in MP4 (Safari), else the browser default. */
const MIME = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/mp4"];
const pickMime = () => MIME.find((m) => MediaRecorder.isTypeSupported(m));

/** The upload's file name: the server and OpenAI read the format from its extension. */
const fileName = (type: string) =>
  type.includes("ogg") ? "voice.ogg" : type.includes("mp4") ? "voice.m4a" : "voice.webm";

export type Recording = {
  /** Stop and get the clip (the microphone is released). */
  stop(): Promise<Blob>;
  /** Stop and drop the clip. */
  cancel(): void;
};

/** Start recording the microphone. Throws a VoiceError when there is no microphone or no permission. */
export async function record(): Promise<Recording> {
  if (typeof MediaRecorder === "undefined")
    throw new VoiceError(t("voice.errors.unsupported"), "unsupported");
  const stream = await openMic();
  const mimeType = pickMime();
  let rec: MediaRecorder;
  try {
    rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  } catch {
    stopTracks(stream);
    throw new VoiceError(t("voice.errors.unsupported"), "unsupported");
  }
  const chunks: Blob[] = [];
  let dropped = false;
  rec.addEventListener("dataavailable", (e) => void (!dropped && e.data.size && chunks.push(e.data)));
  const clip = new Promise<Blob>((resolve, reject) => {
    rec.addEventListener("stop", () => {
      stopTracks(stream);
      resolve(new Blob(chunks, { type: rec.mimeType || mimeType || "audio/webm" }));
    });
    rec.addEventListener("error", () => {
      stopTracks(stream);
      reject(new VoiceError(t("voice.errors.micBusy"), "unsupported"));
    });
  });
  clip.catch(() => undefined); // a cancelled clip's failure is nobody's business
  rec.start();
  const halt = () => {
    if (rec.state !== "inactive") rec.stop();
    else stopTracks(stream);
  };
  return {
    stop() {
      halt();
      return clip;
    },
    cancel() {
      dropped = true;
      chunks.length = 0;
      halt();
    },
  };
}

/** Transcribe a voice note on the server (OpenAI `gpt-transcribe`). Keep the route call here only. */
export async function transcribe(clip: Blob, signal?: AbortSignal): Promise<string> {
  const body = new FormData();
  body.append("file", clip, fileName(clip.type));
  body.append("languages", lang()); // the UI language as a hint; OpenAI still hears any language
  const r = await voicePost<{ text?: string }>("/api/v1/agentic/voice/transcribe", { body, signal });
  return (r.text ?? "").trim();
}
