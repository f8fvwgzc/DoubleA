import { Match, Show, Switch } from "solid-js";
import type { AgenticStatus, useAgenticStatus } from "~/api/queries/oce";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

/**
 * The agents card's line about OpenClaw Enterprise (R90): connected or not, how many agent slots run, and the
 * Console. Nothing while loading; a quiet retry when it fails.
 */
export function OceHeader(props: { status: ReturnType<typeof useAgenticStatus> }) {
  return (
    <Switch>
      {/* `data` only after success: a pending read would suspend the page. */}
      <Match when={props.status.isSuccess && props.status.data}>{(d) => <OceLine data={d()} />}</Match>
      <Match when={props.status.isError}>
        <output class="flex items-center gap-2 text-xs text-muted-foreground">
          {t("agents.oce.loadFailed")}
          <Button
            size="sm"
            variant="ghost"
            class="h-6 px-2 text-xs"
            onClick={() => void props.status.refetch()}
          >
            {t("common.retry")}
          </Button>
        </output>
      </Match>
    </Switch>
  );
}

function OceLine(props: { data: AgenticStatus }) {
  const on = () => props.data.oce.connected;
  return (
    <p class="flex flex-wrap items-center gap-x-1.5 gap-y-1 text-xs text-muted-foreground">
      <span
        aria-hidden="true"
        class={cn("size-1.5 shrink-0 rounded-full", on() ? "bg-emerald-500" : "bg-muted-foreground/40")}
      />
      <Show when={on()} fallback={t("agents.oce.notConnected")}>
        <span>{t("agents.oce.connected")}</span>
        <span aria-hidden="true">·</span>
        <span class="tabular-nums">
          {t("agents.oce.slots", props.data.slots.running, props.data.slots.max)}
        </span>
        <Show when={props.data.oce.console_url}>
          {(url) => (
            <>
              <span aria-hidden="true">·</span>
              <a
                href={url()}
                target="_blank"
                rel="noreferrer"
                class="text-foreground underline-offset-4 hover:underline"
              >
                {t("agents.oce.openConsole")}
              </a>
            </>
          )}
        </Show>
      </Show>
    </p>
  );
}
