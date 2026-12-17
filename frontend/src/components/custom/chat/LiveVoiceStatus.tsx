import { Show } from "solid-js";
import { LoaderCircle } from "lucide-solid";
import { t } from "~/i18n";
import type { LiveState } from "~/lib/voice/realtime";
import { cn } from "~/lib/utils";

const DOT: Record<LiveState, string> = {
  connecting: "bg-muted-foreground/60",
  listening: "bg-emerald-500 animate-pulse motion-reduce:animate-none",
  working: "",
  speaking: "bg-primary animate-pulse motion-reduce:animate-none",
};

/** What live voice is doing, next to its end button. Always mounted, so screen readers hear each change. */
export function LiveVoiceStatus(props: { state: LiveState | null }) {
  return (
    <output
      aria-live="polite"
      class={cn(
        "flex items-center gap-1.5 text-xs whitespace-nowrap text-muted-foreground",
        props.state && "mr-1",
      )}
    >
      <Show when={props.state}>
        {(st) => (
          <>
            <Show
              when={st() === "working"}
              fallback={<span aria-hidden="true" class={cn("size-1.5 rounded-full", DOT[st()])} />}
            >
              <LoaderCircle aria-hidden="true" class="size-3 animate-spin motion-reduce:animate-none" />
            </Show>
            {t(`voice.live.state.${st()}`)}
          </>
        )}
      </Show>
    </output>
  );
}

export type NotePhase = "idle" | "starting" | "recording" | "transcribing";

const clock = (ms: number) => {
  const sec = Math.floor(ms / 1000);
  return `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
};

/** A voice note's pulsing dot and elapsed time while it records; screen readers hear it start and end. */
export function NoteStatus(props: { phase: NotePhase; elapsed: number }) {
  return (
    <>
      <Show when={props.phase === "recording"}>
        <span class="flex items-center gap-1.5 text-xs text-muted-foreground tabular-nums" aria-hidden="true">
          <span class="size-2 animate-pulse rounded-full bg-red-500 motion-reduce:animate-none" />
          {clock(props.elapsed)}
        </span>
      </Show>
      <output class="sr-only" aria-live="polite">
        {props.phase === "recording"
          ? t("voice.mic.recording")
          : props.phase === "transcribing"
            ? t("voice.mic.transcribing")
            : ""}
      </output>
    </>
  );
}
