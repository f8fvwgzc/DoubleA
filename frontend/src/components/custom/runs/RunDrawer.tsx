import { createEffect, createMemo, onCleanup, onMount, Show } from "solid-js";
import { A } from "@solidjs/router";
import { Bot, Pause, Play, Square, X } from "lucide-solid";
import { useRunActions } from "~/api/mutations/runs";
import { useRun, useRunByNumber } from "~/api/queries/runs";
import { RUN_ACTIVE, type Run } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useRunDrawer } from "~/lib/runs/drawer";
import { useRunStream, type StreamState } from "~/lib/runs/stream";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { RunComposer } from "./RunComposer";
import { RunLogView } from "./RunLogView";
import { runKindLabel, RunStatusLabel } from "./RunStatus";

const ASIDE =
  "fixed inset-0 z-40 flex flex-col bg-background md:static md:z-auto md:w-[28rem] md:shrink-0 md:border-l xl:w-[34rem]";

/**
 * Live view of the run in `?run=<number>` (R79). Mount once in the app shell, inside <Agentic>.
 * The number is looked up once; the panel then works with the run's id, which the URL never shows.
 */
export function RunDrawer() {
  const d = useRunDrawer();
  const s = useSession();
  const byNumber = useRunByNumber(s.wsId, d.number);
  const id = () => (d.number() ? byNumber.data?.id : d.ref()); // not a number: an old link with the id
  return (
    <Show when={d.ref()}>
      <Show
        when={id()}
        keyed
        fallback={
          <aside aria-label={t("runs.drawer.label")} class={ASIDE}>
            <header class="flex items-center gap-2 border-b px-4 py-3">
              <h2 class="flex-1 text-sm font-medium">{t("runs.drawer.title", d.number())}</h2>
              <CloseButton onClose={d.close} />
            </header>
            <Show when={byNumber.isError}>
              <p class="p-4 text-sm text-destructive">{(byNumber.error as Error).message}</p>
            </Show>
          </aside>
        }
      >
        {(runId) => <RunPanel id={runId} onClose={d.close} />}
      </Show>
    </Show>
  );
}

const CloseButton = (props: { onClose: () => void }) => (
  <Button size="icon" variant="ghost" class="size-7" aria-label={t("common.close")} onClick={props.onClose}>
    <X />
  </Button>
);

function RunPanel(props: { id: string; onClose: () => void }) {
  const s = useSession();
  const d = useRunDrawer();
  const run = useRun(() => props.id);
  // An old `?run=<id>` link: show the run's number in the URL instead (R79).
  createEffect(() => {
    const r = run.data;
    if (r && d.ref() === r.id) d.fixLink(r);
  });
  const { log, conn } = useRunStream(() => props.id);
  const actions = useRunActions(() => props.id);
  const status = () => log.status ?? run.data?.status ?? null;
  const active = () => !!status() && RUN_ACTIVE.includes(status()!);
  // UI hint only: the server lets the starter or `agent.manage` control a run (Cedar decides).
  const canControl = createMemo(() => run.data?.trigger.by === s.me()?.user.id || s.can("agent.manage"));
  const control = actions.control;
  // Esc closes, unless it is meant for a field or an open menu / dialog.
  const esc = (e: KeyboardEvent) => {
    const typing = e.target instanceof HTMLElement && e.target.closest("input, textarea, [role=dialog]");
    if (e.key === "Escape" && !e.defaultPrevented && !typing) props.onClose();
  };
  onMount(() => {
    document.addEventListener("keydown", esc);
    onCleanup(() => document.removeEventListener("keydown", esc));
  });
  return (
    <aside aria-label={t("runs.drawer.label")} class={ASIDE}>
      <header class="flex flex-col gap-2 border-b px-4 py-3">
        <div class="flex items-center gap-2">
          <Bot class="size-4 shrink-0 text-violet-500" />
          <h2 class="min-w-0 truncate text-sm font-medium">
            <Show when={run.data} fallback={t("runs.drawer.label")}>
              {(r) => (
                <>
                  {t("runs.drawer.title", r().number)} · {r().agent_key}
                  <span class="font-normal text-muted-foreground"> · {runKindLabel(r().kind)}</span>
                </>
              )}
            </Show>
          </h2>
          <span class="ml-auto">
            <RunStatusLabel status={status()} />
          </span>
          <CloseButton onClose={props.onClose} />
        </div>
        <Meta run={run.data} model={log.model} conn={conn()} />
        <Show when={active() && canControl()}>
          <div class="flex gap-2">
            <Show
              when={status() === "paused"}
              fallback={
                <Button
                  size="sm"
                  variant="outline"
                  disabled={control.isPending || status() === "queued"}
                  onClick={() => control.mutate("pause")}
                >
                  <Pause /> {t("runs.drawer.pause")}
                </Button>
              }
            >
              <Button
                size="sm"
                variant="outline"
                disabled={control.isPending}
                onClick={() => control.mutate("resume")}
              >
                <Play /> {t("runs.drawer.resume")}
              </Button>
            </Show>
            <Button
              size="sm"
              variant="outline"
              class="text-destructive hover:text-destructive"
              disabled={control.isPending}
              onClick={() => control.mutate("stop")}
            >
              <Square /> {t("runs.drawer.stop")}
            </Button>
          </div>
        </Show>
      </header>
      <Show
        when={!run.isError}
        fallback={
          <p class="p-4 text-sm text-destructive">
            {(run.error as Error | null)?.message ?? t("runs.drawer.notFound")}
          </p>
        }
      >
        <RunLogView log={log} live={active()} canControl={canControl()} actions={actions} />
        <Show when={active() && canControl()}>
          <RunComposer
            busy={actions.message.isPending}
            paused={status() === "paused"}
            onSend={(text) => actions.message.mutateAsync(text)}
          />
        </Show>
      </Show>
    </aside>
  );
}

const CONN: Record<StreamState["state"], { label: () => string; dot: string }> = {
  connecting: { label: () => t("runs.conn.connecting"), dot: "bg-amber-500" },
  live: { label: () => t("runs.conn.live"), dot: "bg-emerald-500" },
  reconnecting: { label: () => t("runs.conn.reconnecting"), dot: "bg-amber-500" },
  done: { label: () => t("runs.conn.done"), dot: "bg-muted-foreground/50" },
  error: { label: () => t("runs.conn.error"), dot: "bg-red-500" },
};

/** Issue link, model and the stream connection state. */
function Meta(props: { run?: Run; model?: string; conn: StreamState }) {
  const c = () => CONN[props.conn.state];
  return (
    <div class="flex min-w-0 flex-col gap-1 text-xs text-muted-foreground">
      <div class="flex items-center gap-2">
        <Show when={props.run?.trigger.issue_identifier}>
          {(ref) => (
            <A href={`/issue/${ref()}`} class="font-medium text-foreground hover:underline">
              {ref()}
            </A>
          )}
        </Show>
        <Show when={props.model ?? props.run?.model}>{(m) => <span class="truncate">{m()}</span>}</Show>
        <span class="ml-auto flex items-center gap-1.5" title={props.conn.detail}>
          <span class={cn("size-1.5 rounded-full", c().dot)} />
          {props.conn.state === "error" && props.conn.detail ? props.conn.detail : c().label()}
        </span>
      </div>
      <Show when={props.run?.input.message}>
        {(m) => (
          <p class="line-clamp-2" title={m()}>
            {m()}
          </p>
        )}
      </Show>
    </div>
  );
}
