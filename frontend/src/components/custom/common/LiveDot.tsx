import { t } from "~/i18n";
import { liveStatus, liveTransport } from "~/lib/realtime";
import { cn } from "~/lib/utils";

const KEY = {
  live: "shell.realtime.live",
  connecting: "shell.realtime.connecting",
  offline: "shell.realtime.offline",
} as const;
const DOT = { live: "bg-emerald-500", connecting: "bg-amber-500", offline: "bg-red-500" } as const;
const transport = () => liveTransport().toUpperCase();

/** Realtime connection state and the transport in use (WebSocket, or SSE after a fallback). */
export function LiveDot() {
  return (
    <span
      class="flex items-center gap-1.5 text-xs text-muted-foreground"
      title={t("shell.realtime.via", transport())}
    >
      <span class={cn("size-1.5 rounded-full", DOT[liveStatus()])} />
      {t(KEY[liveStatus()])} · {transport()}
    </span>
  );
}
