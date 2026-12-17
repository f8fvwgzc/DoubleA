import type { JSX } from "solid-js";
import { Dynamic } from "solid-js/web";
import { Ban, CircleCheck, CircleDashed, CirclePause, CircleX, Hand, LoaderCircle } from "lucide-solid";
import type { Run, RunStatus } from "~/api/types";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

const LOOK: Record<RunStatus, { icon: (p: { class?: string }) => JSX.Element; class: string }> = {
  queued: { icon: CircleDashed, class: "text-muted-foreground" },
  running: { icon: LoaderCircle, class: "animate-spin text-primary motion-reduce:animate-none" },
  waiting: { icon: Hand, class: "text-amber-600 dark:text-amber-500" },
  paused: { icon: CirclePause, class: "text-muted-foreground" },
  succeeded: { icon: CircleCheck, class: "text-emerald-600 dark:text-emerald-500" },
  failed: { icon: CircleX, class: "text-destructive" },
  canceled: { icon: Ban, class: "text-muted-foreground" },
};

/** The status in the UI language (an unknown status as it is; "Connecting" while there is none). */
export const runStatusLabel = (s: RunStatus | null | undefined) =>
  s ? (LOOK[s] ? t(`runs.status.${s}`) : s) : t("runs.status.connecting");

const KINDS = new Set(["chat", "propose", "plan", "code"]);
/** "chat", "code", … in the UI language (an unknown kind as it is). */
export const runKindLabel = (k: string) => (KINDS.has(k) ? t(`runs.kind.${k as Run["kind"]}`) : k);

/** Status of a run as an icon (spinner while running). */
export function RunStatusIcon(props: { status: RunStatus | null | undefined; class?: string }) {
  const look = () => LOOK[props.status ?? "queued"] ?? LOOK.queued;
  return (
    <Dynamic
      component={look().icon}
      class={cn("size-4 shrink-0", look().class, props.class)}
      aria-label={runStatusLabel(props.status)}
    />
  );
}

/** Icon + label, for headers. */
export function RunStatusLabel(props: { status: RunStatus | null | undefined }) {
  return (
    <span class="inline-flex items-center gap-1.5 text-xs font-medium">
      <RunStatusIcon status={props.status} class="size-3.5" />
      {runStatusLabel(props.status)}
    </span>
  );
}
