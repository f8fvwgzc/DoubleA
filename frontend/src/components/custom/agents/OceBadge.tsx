import { Show } from "solid-js";
import { LoaderCircle } from "lucide-solid";
import type { AgentOceStatus, OceState } from "~/api/queries/oce";
import { Badge } from "~/components/ui/badge";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

/** Quiet when stopped or missing, an accent when running, the error tone when it cannot start. */
const TONE: Record<OceState, string> = {
  absent: "text-muted-foreground",
  stopped: "text-muted-foreground",
  deploying: "text-muted-foreground",
  running: "border-emerald-500/30 bg-emerald-500/10 text-emerald-700 dark:text-emerald-400",
  failed: "border-destructive/30 bg-destructive/10 text-destructive",
};

/** The badge text; a reason is added only when the server gives one. Unknown states get no badge. */
function label(a: AgentOceStatus): string | undefined {
  switch (a.state) {
    case "stopped":
      return t("agents.oce.stopped");
    case "deploying":
      return t("agents.oce.starting");
    case "running":
      return t("agents.oce.running");
    case "failed":
      return a.reason ? t("agents.oce.failed", a.reason) : t("agents.oce.failedBare");
    case "absent":
      return a.reason ? t("agents.oce.absent", a.reason) : t("agents.oce.absentBare");
    default:
      return undefined;
  }
}

/**
 * Where an active agent is in OpenClaw Enterprise (R90), from `GET /agentic/status`, and a link to it in the
 * OCE Console when there is one.
 */
export function OceBadge(props: { item: AgentOceStatus }) {
  return (
    <>
      <Show when={label(props.item)}>
        {(text) => (
          <Badge
            variant="outline"
            class={cn("max-w-full shrink justify-start text-left whitespace-normal", TONE[props.item.state])}
          >
            <Show when={props.item.state === "deploying"}>
              <LoaderCircle aria-hidden="true" class="animate-spin motion-reduce:animate-none" />
            </Show>
            {text()}
          </Badge>
        )}
      </Show>
      <Show when={props.item.console_url}>
        {(url) => (
          <a
            href={url()}
            target="_blank"
            rel="noreferrer"
            class="text-xs text-muted-foreground underline-offset-4 hover:text-foreground hover:underline"
          >
            {t("agents.oce.console")}
            {/* Every row has this link: the name tells them apart in a screen reader's links list. */}
            <span class="sr-only"> ({props.item.name})</span>
          </a>
        )}
      </Show>
    </>
  );
}
