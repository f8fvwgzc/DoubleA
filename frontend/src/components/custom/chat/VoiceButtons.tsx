import { createEffect, createSignal, Match, on, onCleanup, Show, Switch } from "solid-js";
import { AudioLines, LoaderCircle, Mic, PhoneOff, Square } from "lucide-solid";
import { Agentic } from "~/components/custom/common/Agentic";
import { t } from "~/i18n";
import { useUsableAgents } from "~/lib/agents/usable";
import { chatStore } from "~/lib/chat/store";
import type { Chat } from "~/lib/chat/types";
import { cn } from "~/lib/utils";
import { liveVoice } from "~/lib/voice/live";
import { MAX_NOTE_MS, record, transcribe, useVoiceReport, type Recording } from "~/lib/voice/recorder";
import { LiveVoiceStatus, NoteStatus, type NotePhase } from "./LiveVoiceStatus";

/** The round primary button of the composer's last slot: Send, Stop and live voice look alike. */
export const ROUND =
  "inline-flex shrink-0 items-center justify-center rounded-full bg-primary text-primary-foreground transition-[background-color,opacity] outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-offset-2 focus-visible:ring-offset-background disabled:pointer-events-none disabled:opacity-40";

const BASE =
  "inline-flex size-8 shrink-0 items-center justify-center outline-none transition-[background-color,color] focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4";

/** Voice note: click (or Esc) to stop, then the server transcribes it and `onText` gets the text. */
export function MicButton(props: { onText: (text: string) => void; disabled?: boolean }) {
  const report = useVoiceReport("voice.errors.noteFailed");
  const [phase, setPhase] = createSignal<NotePhase>("idle");
  const [elapsed, setElapsed] = createSignal(0);
  let rec: Recording | undefined;
  let tick: ReturnType<typeof setInterval> | undefined;
  const ctrl = new AbortController(); // aborted on unmount

  const start = async () => {
    setPhase("starting");
    try {
      rec = await record();
    } catch (e) {
      setPhase("idle");
      return report(e);
    }
    if (ctrl.signal.aborted) return rec.cancel();
    const t0 = Date.now();
    setElapsed(0);
    tick = setInterval(() => {
      setElapsed(Date.now() - t0);
      if (elapsed() >= MAX_NOTE_MS) void finish();
    }, 250);
    setPhase("recording");
  };

  const finish = async () => {
    const r = rec;
    if (phase() !== "recording" || !r) return;
    rec = undefined;
    clearInterval(tick);
    setPhase("transcribing");
    try {
      const clip = await r.stop();
      const text = clip.size ? await transcribe(clip, ctrl.signal) : "";
      if (text && !ctrl.signal.aborted) props.onText(text);
    } catch (e) {
      if (!ctrl.signal.aborted) report(e);
    } finally {
      setPhase("idle");
    }
  };

  // Esc stops the note wherever focus is (and only that: the panel or dialog around stays open).
  const onKey = (e: KeyboardEvent) => {
    if (e.key !== "Escape" || e.isComposing || phase() !== "recording") return;
    e.preventDefault();
    e.stopPropagation();
    void finish();
  };
  createEffect(() => {
    if (phase() !== "recording") return;
    window.addEventListener("keydown", onKey, true);
    onCleanup(() => window.removeEventListener("keydown", onKey, true));
  });
  onCleanup(() => {
    ctrl.abort();
    clearInterval(tick);
    rec?.cancel();
  });

  const busy = () => phase() === "starting" || phase() === "transcribing";
  const label = () =>
    phase() === "transcribing"
      ? t("voice.mic.transcribing")
      : phase() === "recording"
        ? t("voice.mic.stop")
        : t("voice.mic.start");
  return (
    <Agentic>
      <div class="flex items-center gap-1.5">
        <NoteStatus phase={phase()} elapsed={elapsed()} />
        {/* Busy states use aria-disabled, not disabled, so keyboard focus stays on the button. */}
        <button
          type="button"
          class={cn(
            BASE,
            "rounded-md hover:bg-accent aria-disabled:cursor-default aria-disabled:hover:bg-transparent",
            phase() === "recording" ? "text-red-500" : "text-muted-foreground hover:text-foreground",
          )}
          aria-pressed={phase() === "recording"}
          aria-disabled={busy()}
          aria-label={label()}
          title={label()}
          disabled={props.disabled && phase() === "idle"}
          onClick={() => (phase() === "idle" ? void start() : phase() === "recording" && void finish())}
        >
          <Switch fallback={<Mic />}>
            <Match when={busy()}>
              <LoaderCircle class="animate-spin motion-reduce:animate-none" />
            </Match>
            <Match when={phase() === "recording"}>
              <Square class="fill-current" />
            </Match>
          </Switch>
        </button>
      </div>
    </Agentic>
  );
}

/**
 * Live voice: OpenAI realtime talks with the person and hands work to the chat's agent (each ask is a chat
 * turn). Only a view of the call in lib/voice/live.ts: unmounting this button never ends the call. The call
 * needs a real agent (R89): "Automatic" becomes the first usable one, as if picked; with none it is off.
 */
export function LiveButton(props: {
  ws: string;
  chat: () => Chat | undefined;
  ensureChat: () => Chat;
  disabled?: boolean;
  class?: string;
}) {
  const report = useVoiceReport("voice.errors.liveFailed");
  const agents = useUsableAgents(() => props.ws);
  const noAgent = () => agents.list().length === 0;
  // A call started here before the new chat is on screen (the Agent page navigates to it a moment later).
  const [started, setStarted] = createSignal<string>();
  createEffect(
    on(
      () => props.chat()?.id,
      () => setStarted(undefined),
      { defer: true },
    ),
  );
  const chatId = () => props.chat()?.id ?? started();
  const state = () => liveVoice.state(chatId());
  const label = () => (state() ? t("voice.live.stop") : t("voice.live.start"));
  const toggle = () => {
    const id = chatId();
    if (id && state()) return liveVoice.end(id);
    if (noAgent()) return;
    const c = props.chat() ?? props.ensureChat();
    // Set before the call starts: live.ts ends a call whose chat gets another agent.
    const key = agents.resolve(c.agent_key);
    if (key && key !== c.agent_key) chatStore.setSettings(c.id, { agent_key: key });
    setStarted(c.id);
    void liveVoice.start(chatStore.get(c.id) ?? c, report);
  };

  return (
    <Agentic>
      <div class="flex items-center">
        <LiveVoiceStatus state={state()} />
        {/* One button for start and end, so keyboard focus stays on it when the call starts. */}
        <button
          type="button"
          class={cn(ROUND, props.class, state() && "bg-destructive text-white hover:bg-destructive/90")}
          aria-label={label()}
          title={label()}
          disabled={(props.disabled || noAgent()) && !state()}
          onClick={toggle}
        >
          <Show when={state()} fallback={<AudioLines />}>
            <PhoneOff />
          </Show>
        </button>
      </div>
    </Agentic>
  );
}
