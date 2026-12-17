import { For, Match, Show, Switch } from "solid-js";
import { Bot, CircleAlert, LoaderCircle, Paperclip } from "lucide-solid";
import { t } from "~/i18n";
import type { ChatMsg, Deploying } from "~/lib/chat/types";
import { useRunDrawer } from "~/lib/runs/drawer";
import { ChatApproval } from "./ChatApproval";

/**
 * One message of a chat thread (R82). Mine: a muted bubble on the right. The agent's: plain text on the
 * left, under its name at the start of each reply; before its first text, "Starting <name> in OpenClaw
 * Enterprise…" or "Waiting for a free agent slot…" while OCE gets its agent ready (R90), else typing dots. Errors
 * in red. Approvals: a card to answer. Notes from the app itself ("Stopped."): a small muted line.
 */
export function ChatMessage(props: {
  msg: ChatMsg;
  /** Shown above the message: the first agent message after each of mine. */
  agentName?: string;
  /** The reply is still streaming (the chat is busy and this is its last message). */
  streaming?: boolean;
}) {
  return (
    <Switch>
      <Match when={props.msg.who === "me"}>
        <div class="flex flex-col items-end gap-1.5">
          <Show when={props.msg.attachments?.length}>
            <ul aria-label={t("thread.attachments")} class="flex max-w-[85%] flex-wrap justify-end gap-1">
              <For each={props.msg.attachments}>
                {(a) => (
                  <li
                    title={a.name}
                    class="inline-flex max-w-56 items-center gap-1 rounded-md border bg-background px-2 py-0.5 text-xs text-muted-foreground"
                  >
                    <Paperclip aria-hidden="true" class="size-3 shrink-0" />
                    <span class="truncate">{a.name}</span>
                  </li>
                )}
              </For>
            </ul>
          </Show>
          <p class="max-w-[85%] rounded-lg bg-muted px-3 py-2 break-words whitespace-pre-wrap">
            {props.msg.text}
          </p>
        </div>
      </Match>
      <Match when={props.msg.who === "agent"}>
        <div class="flex flex-col items-start gap-1">
          <Show when={props.agentName}>
            <p class="flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
              <Bot aria-hidden="true" class="size-3.5 text-violet-500" />
              {props.agentName}
            </p>
          </Show>
          <Show
            when={props.msg.text}
            fallback={
              <Show when={props.streaming}>
                <Show when={props.msg.deploying} fallback={<Typing />}>
                  {(d) => (
                    <p class="flex min-h-6 items-center gap-1.5 text-xs text-muted-foreground">
                      <LoaderCircle
                        aria-hidden="true"
                        class="size-3.5 animate-spin motion-reduce:animate-none"
                      />
                      {deployLine(d())}
                    </p>
                  )}
                </Show>
              </Show>
            }
          >
            <p class="max-w-full leading-relaxed break-words whitespace-pre-wrap">{props.msg.text}</p>
          </Show>
          <OpenRun runId={props.msg.runId} />
        </div>
      </Match>
      <Match when={props.msg.who === "error"}>
        <div class="flex flex-col items-start gap-1">
          <p class="flex items-start gap-2 break-words whitespace-pre-wrap text-destructive">
            <CircleAlert aria-hidden="true" class="mt-0.5 size-4 shrink-0" />
            <span class="min-w-0">{props.msg.text}</span>
          </p>
          <OpenRun runId={props.msg.runId} />
        </div>
      </Match>
      <Match when={props.msg.who === "note"}>
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <p class="break-words whitespace-pre-wrap">{props.msg.text}</p>
          <OpenRun runId={props.msg.runId} />
        </div>
      </Match>
      <Match when={props.msg.who === "approval" && props.msg.approval}>
        {(a) => <ChatApproval approval={a()} />}
      </Match>
    </Switch>
  );
}

/** The reply's line while OCE starts its agent or waits for a slot (the run log words `agent.deploying` alike). */
export const deployLine = (d: Deploying) =>
  d.reason === "waiting" ? t("runs.log.slotWait") : t("runs.log.starting", d.name || undefined);

function Typing() {
  return (
    <span class="inline-flex h-6 items-center gap-1">
      {/* Read out by the log as it appears; the dots are only for the eye. */}
      <span class="sr-only">{t("thread.thinking")}</span>
      <For each={["0ms", "200ms", "400ms"]}>
        {(delay) => (
          <span
            aria-hidden="true"
            style={{ "animation-delay": delay }}
            class="size-1.5 animate-pulse rounded-full bg-muted-foreground/60 motion-reduce:animate-none"
          />
        )}
      </For>
    </span>
  );
}

function OpenRun(props: { runId?: string }) {
  const drawer = useRunDrawer();
  return (
    <Show when={props.runId}>
      {(id) => (
        <button
          type="button"
          class="rounded-sm text-xs text-muted-foreground underline-offset-4 transition-colors outline-none hover:text-foreground hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
          onClick={() => void drawer.openById(id())}
        >
          {t("thread.openRun")}
        </button>
      )}
    </Show>
  );
}
