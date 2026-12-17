import { createEffect, createSignal, createUniqueId, For, Show } from "solid-js";
import { useParams, useSearchParams } from "@solidjs/router";
import { Bot, Play } from "lucide-solid";
import { useCreateTask, useUpdateTask } from "~/api/mutations/tasks";
import { zTaskCreate } from "~/api/gen/zod.gen";
import { useTasks } from "~/api/queries/issues";
import type { Status, Task } from "~/api/types";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import * as z from "zod";
import { check } from "~/lib/form";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { Agentic } from "../common/Agentic";
import { FieldError } from "../common/FieldError";
import { RunTaskDialog } from "../runs/RunTaskDialog";
import { StatusIcon } from "./StatusIcon";

const next = (st: Status): Status => (st === "Done" ? "Backlog" : "Done");

/** The generated TaskCreate schema, with the title trimmed and messages in the UI language. */
const schema = () =>
  zTaskCreate.extend({
    title: z.string().trim().min(1, t("issues.tasks.required")).max(500, t("issues.tasks.tooLong")),
  });

/**
 * Sub-tasks of an issue. Click the icon to toggle done (optimistic). Agent-made tasks show a bot.
 * Each shows its public id (ENG-12.3, R79); `/issue/ENG-12/task/ENG-12.3` (or an old
 * `?task=ENG-12.3` link) scrolls to that task and highlights it.
 * Agentic: the play button runs the task with an agent and opens the live view.
 */
export function IssueTasks(props: { issueId: string }) {
  const s = useSession();
  const tasks = useTasks(() => props.issueId);
  const [title, setTitle] = createSignal("");
  // Refused (offline, 403, 5xx): the title comes back unless a new one is being typed, and only on
  // the issue it was for (this component stays mounted when the page moves to another issue).
  const create = useCreateTask(
    () => props.issueId,
    (b, forIssue) => forIssue === props.issueId && setTitle((cur) => cur || b.title),
  );
  const update = useUpdateTask(() => props.issueId);
  const [error, setError] = createSignal<string>();
  const [runTask, setRunTask] = createSignal<Task>();
  const errorId = createUniqueId();
  const route = useParams<{ task?: string }>();
  const [query] = useSearchParams<{ task?: string }>();
  const target = () => route.task ?? query.task; // the path (R85); the query only for links from before it
  const linked = (x: Task) => !!target() && target() === x.identifier;
  createEffect(() => {
    if (target() && tasks.data?.some(linked))
      document.getElementById(`task-${target()}`)?.scrollIntoView({ block: "center" });
  });
  const add = (e: Event) => {
    e.preventDefault();
    const r = check(schema(), { title: title(), status: "Backlog", sort_order: tasks.data?.length ?? 0 });
    if (!r.ok) return setError(r.errors.title ?? r.errors["_form"]);
    create.mutate(r.data);
    setTitle("");
  };
  const done = () => tasks.data?.filter((x) => x.status === "Done").length ?? 0;
  return (
    <section class="flex flex-col gap-1" aria-label={t("issues.tasks.label")}>
      <h3 class="text-sm font-medium">
        {t("issues.tasks.heading")}{" "}
        <span class="text-muted-foreground tabular-nums">
          {done()}/{tasks.data?.length ?? 0}
        </span>
      </h3>
      <Show when={tasks.isPending && !props.issueId.startsWith("temp-")}>
        <Skeleton class="h-6 w-2/3" />
        <Skeleton class="h-6 w-1/2" />
      </Show>
      <For each={tasks.data}>
        {(task) => (
          <div
            id={`task-${task.identifier}`}
            aria-current={linked(task) ? "true" : undefined}
            class={cn(
              "group flex items-center gap-2 rounded px-1 py-1 text-sm hover:bg-accent/50",
              linked(task) && "bg-accent ring-1 ring-primary/40",
            )}
          >
            <button
              aria-label={
                task.status === "Done"
                  ? t("issues.tasks.reopen", task.title)
                  : t("issues.tasks.markDone", task.title)
              }
              disabled={s.readOnly()}
              onClick={() => update.mutate({ id: task.id, patch: { status: next(task.status) } })}
            >
              <StatusIcon status={task.status} />
            </button>
            <Show when={task.identifier}>
              <span class="shrink-0 text-xs text-muted-foreground tabular-nums">{task.identifier}</span>
            </Show>
            <span class={cn("flex-1", task.status === "Done" && "text-muted-foreground line-through")}>
              {task.title}
            </span>
            <Show when={task.source === "agent"}>
              <Bot class="size-3.5 text-violet-500" aria-label={t("issues.tasks.byAgent")} />
            </Show>
            <Agentic>
              <Show when={!s.readOnly() && task.status !== "Done"}>
                <button
                  aria-label={t("issues.tasks.run", task.title)}
                  title={t("issues.tasks.runTitle")}
                  onClick={() => setRunTask(task)}
                  class="text-muted-foreground opacity-0 group-hover:opacity-100 hover:text-foreground focus-visible:opacity-100 [@media(hover:none)]:opacity-100"
                >
                  <Play class="size-3.5" />
                </button>
              </Show>
            </Agentic>
          </div>
        )}
      </For>
      <Show when={!s.readOnly()}>
        <form onSubmit={add} class="flex flex-col gap-1">
          <Input
            placeholder={t("issues.tasks.placeholder")}
            aria-label={t("issues.tasks.newTask")}
            aria-invalid={error() ? true : undefined}
            aria-describedby={error() ? errorId : undefined}
            class="h-8"
            value={title()}
            onInput={(e) => {
              setTitle(e.currentTarget.value);
              setError(undefined);
            }}
          />
          <FieldError id={errorId} message={error()} />
        </form>
      </Show>
      <Agentic>
        <RunTaskDialog task={runTask()} onClose={() => setRunTask(undefined)} />
      </Agentic>
    </section>
  );
}
