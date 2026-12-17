import { For, Show, type JSX, type ParentProps } from "solid-js";
import { CircleCheck, CircleX, FileDiff, LoaderCircle, Terminal, Wrench } from "lucide-solid";
import { t } from "~/i18n";
import type { FileChange, RunItem } from "~/lib/runs/log";
import { cn } from "~/lib/utils";

type Of<T extends RunItem["t"]> = Extract<RunItem, { t: T }>;

/** State of one trace row: spinner while it runs, then a check or a cross. */
function State(props: { done: boolean; ok: boolean }) {
  return (
    <Show
      when={props.done}
      fallback={
        <LoaderCircle
          class="size-3.5 animate-spin text-muted-foreground motion-reduce:animate-none"
          aria-label={t("runs.status.running")}
        />
      }
    >
      <Show
        when={props.ok}
        fallback={<CircleX class="size-3.5 text-destructive" aria-label={t("runs.status.failed")} />}
      >
        <CircleCheck
          class="size-3.5 text-emerald-600 dark:text-emerald-500"
          aria-label={t("runs.trace.done")}
        />
      </Show>
    </Show>
  );
}

/** A collapsible trace: one line (icon, title, state) and the details below when opened. */
function Trace(
  props: ParentProps<{ icon: JSX.Element; title: JSX.Element; state?: JSX.Element; open?: boolean }>,
) {
  return (
    <details open={props.open} class="group rounded-md border bg-muted/30 text-xs">
      <summary class="flex cursor-pointer list-none items-center gap-2 px-2.5 py-1.5 select-none [&::-webkit-details-marker]:hidden">
        <span class="text-muted-foreground [&_svg]:size-3.5">{props.icon}</span>
        <span class="min-w-0 flex-1 truncate font-mono">{props.title}</span>
        {props.state}
      </summary>
      <div class="border-t px-2.5 py-2">{props.children}</div>
    </details>
  );
}

const Pre = (props: { text: string; class?: string }) => (
  <pre
    class={cn(
      "max-h-72 overflow-auto font-mono text-[11px] leading-relaxed break-all whitespace-pre-wrap",
      props.class,
    )}
  >
    {props.text}
  </pre>
);

const tone = (l: string) =>
  l.startsWith("+") && !l.startsWith("+++")
    ? "bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
    : l.startsWith("-") && !l.startsWith("---")
      ? "bg-red-500/10 text-red-700 dark:text-red-400"
      : l.startsWith("@@")
        ? "text-muted-foreground"
        : "";

/** Unified diff with added / removed lines tinted. */
export function Diff(props: { diff: string }) {
  return (
    <pre class="max-h-96 overflow-auto font-mono text-[11px] leading-relaxed">
      <For each={props.diff.split("\n")}>
        {(l) => <div class={cn("px-1 whitespace-pre", tone(l))}>{l || " "}</div>}
      </For>
    </pre>
  );
}

const json = (v: unknown) => (typeof v === "string" ? v : JSON.stringify(v, null, 2));
const kindOf = (c: FileChange) =>
  typeof c.kind === "string" ? c.kind : String((c.kind as { type?: string } | undefined)?.type ?? "edit");
type Change = "add" | "delete" | "update" | "edit";
const CHANGES = new Set(["add", "delete", "update", "edit"]);
/** add / delete / update in the UI language (an unknown kind as it is). */
const changeLabel = (k: string) => (CHANGES.has(k) ? t(`runs.change.${k as Change}`) : k);

export function CommandTrace(props: { it: Of<"command"> }) {
  const done = () => props.it.status !== "started" && props.it.status !== "inProgress";
  return (
    <Trace
      icon={<Terminal />}
      title={props.it.command}
      state={<State done={done()} ok={(props.it.exit ?? 0) === 0 && props.it.status !== "failed"} />}
    >
      <Show when={props.it.cwd}>
        {(cwd) => <p class="mb-1 font-mono text-muted-foreground">{t("runs.trace.cwd", cwd())}</p>}
      </Show>
      <Show when={props.it.output} fallback={<p class="text-muted-foreground">{t("runs.trace.noOutput")}</p>}>
        <Pre text={props.it.output} />
      </Show>
      <Show when={props.it.exit != null}>
        <p class="mt-1 text-muted-foreground tabular-nums">{t("runs.trace.exit", props.it.exit!)}</p>
      </Show>
    </Trace>
  );
}

export function FilesTrace(props: { it: Of<"files"> }) {
  const title = () =>
    props.it.changes.map((c) => c.path.split("/").pop()).join(", ") || t("runs.trace.fileChange");
  return (
    <Trace
      icon={<FileDiff />}
      title={title()}
      state={
        <State
          done={props.it.status !== "started" && props.it.status !== "inProgress"}
          ok={props.it.status !== "failed" && props.it.status !== "declined"}
        />
      }
    >
      <For each={props.it.changes}>
        {(c) => (
          <div class="mb-2 last:mb-0">
            <p class="mb-1 font-mono">
              <span class="text-muted-foreground">{changeLabel(kindOf(c))}</span> {c.path}
            </p>
            <Show when={c.diff}>{(d) => <Diff diff={d()} />}</Show>
          </div>
        )}
      </For>
    </Trace>
  );
}

export function DiffTrace(props: { it: Of<"diff"> }) {
  return (
    <Trace icon={<FileDiff />} title={t("runs.trace.allChanges")}>
      <Show when={props.it.diff} fallback={<p class="text-muted-foreground">{t("runs.trace.noChanges")}</p>}>
        <Diff diff={props.it.diff} />
      </Show>
    </Trace>
  );
}

export function ToolTrace(props: { it: Of<"tool"> }) {
  return (
    <Trace
      icon={<Wrench />}
      title={props.it.name}
      state={<State done={props.it.done} ok={props.it.ok !== false} />}
    >
      <Show when={props.it.args != null}>
        <p class="mb-1 text-muted-foreground">{t("runs.trace.args")}</p>
        <Pre text={json(props.it.args)} class="mb-2" />
      </Show>
      <Show when={props.it.done} fallback={<p class="text-muted-foreground">{t("runs.trace.waiting")}</p>}>
        <p class="mb-1 text-muted-foreground">{t("runs.trace.result")}</p>
        <Pre text={json(props.it.result ?? null)} />
      </Show>
    </Trace>
  );
}
