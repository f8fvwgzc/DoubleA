import { Match, Show, Switch } from "solid-js";
import { A } from "@solidjs/router";
import { Bot, GitPullRequest, Package } from "lucide-solid";
import { t } from "~/i18n";
import { AGENTS_SETUP } from "~/lib/agents/consts";
import { effortLabel } from "~/lib/chat/models";
import type { RunItem } from "~/lib/runs/log";
import { cn } from "~/lib/utils";
import { runStatusLabel, RunStatusIcon } from "./RunStatus";
import { CommandTrace, DiffTrace, FilesTrace, ToolTrace } from "./RunTrace";

type Of<T extends RunItem["t"]> = Extract<RunItem, { t: T }>;
/** Runner keys (oce-svc harness `runner`) by product name; an unknown one shows as it is. */
const RUNNERS: Record<string, string> = { oce: "OpenClaw Enterprise", codex: "Codex" };
/** Reasoning effort with the model settings' labels (an unknown one as it is). */
const effort = (e?: string) => e && effortLabel(e);

/** A run state change, worded here so it follows the UI language. */
const say = (it: Of<"state">) => {
  switch (it.say) {
    case "queued":
      return t("runs.log.queued", it.runner && (RUNNERS[it.runner] ?? it.runner));
    case "started":
      return t("runs.log.started", it.model, effort(it.effort));
    case "deploying": // R90: the same words as the chat's pending reply
      return it.reason === "waiting" ? t("runs.log.slotWait") : t("runs.log.starting", it.name);
    case "workspace":
      return t("runs.log.workspace", it.branch);
    default:
      return t(`runs.log.${it.say}`);
  }
};

/** One row of the live log. Approvals are rendered by the log view (they need the run's actions). */
export function RunItemView(props: { it: RunItem; live: boolean }) {
  const as = <T extends RunItem["t"]>(type: T) => (props.it.t === type ? (props.it as Of<T>) : undefined);
  return (
    <Switch>
      <Match when={as("text")}>
        {(it) => (
          <p class="text-sm leading-relaxed whitespace-pre-wrap">
            {it().text}
            <Show when={!it().done && props.live}>
              <span
                aria-hidden="true"
                class="ml-0.5 inline-block h-3.5 w-1.5 translate-y-0.5 animate-pulse bg-foreground/60 motion-reduce:animate-none"
              />
            </Show>
          </p>
        )}
      </Match>
      <Match when={as("user")}>
        {(it) => (
          <div class="ml-8 self-end rounded-lg bg-primary px-3 py-2 text-sm text-primary-foreground">
            <p class="whitespace-pre-wrap">{it().text}</p>
            <Show when={it().queued}>
              <p class="mt-0.5 text-[11px] opacity-75">{t("runs.log.userQueued")}</p>
            </Show>
          </div>
        )}
      </Match>
      <Match when={as("command")}>{(it) => <CommandTrace it={it()} />}</Match>
      <Match when={as("files")}>{(it) => <FilesTrace it={it()} />}</Match>
      <Match when={as("diff")}>{(it) => <DiffTrace it={it()} />}</Match>
      <Match when={as("tool")}>{(it) => <ToolTrace it={it()} />}</Match>
      <Match when={as("artifact")}>
        {(it) => (
          <p class="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs">
            <Show
              when={it().kind === "pull_request"}
              fallback={<Package class="size-3.5 text-muted-foreground" />}
            >
              <GitPullRequest class="size-3.5 text-violet-500" />
            </Show>
            <Show when={it().url} fallback={<span class="truncate">{it().title ?? it().kind}</span>}>
              <a
                href={it().url}
                target="_blank"
                rel="noreferrer"
                class="truncate underline-offset-2 hover:underline"
              >
                {it().title ? t("runs.log.pullRequest", it().title!) : it().url}
              </a>
            </Show>
          </p>
        )}
      </Match>
      <Match when={as("proposal")}>
        {(it) => (
          // Agent proposals live in the agents section of /organization (R82), not on the chat page.
          <A
            href={AGENTS_SETUP}
            class="flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-xs hover:bg-accent/50"
          >
            <Bot class="size-3.5 text-violet-500" />
            {t("runs.log.proposed")} <span class="font-medium">{it().name}</span>
            <span class="text-muted-foreground">{it().key}</span>
          </A>
        )}
      </Match>
      <Match when={as("state")}>{(it) => <p class="text-xs text-muted-foreground">{say(it())}</p>}</Match>
      <Match when={as("note")}>
        {(it) => (
          <p class={cn("text-xs", it().tone === "error" ? "text-destructive" : "text-muted-foreground")}>
            {it().text || t("runs.log.error")}
          </p>
        )}
      </Match>
      <Match when={as("finished")}>
        {(it) => (
          <div class="flex flex-col gap-1 border-t pt-3 text-xs">
            <p class="flex items-center gap-1.5 font-medium">
              <RunStatusIcon status={it().status} class="size-3.5" />
              {t("runs.log.finished", runStatusLabel(it().status))}
            </p>
            <Show when={it().error}>
              <p class="whitespace-pre-wrap text-destructive">{it().error}</p>
            </Show>
          </div>
        )}
      </Match>
    </Switch>
  );
}
