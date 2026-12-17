import { createSignal, For, Match, onCleanup, onMount, Show, Switch } from "solid-js";
import { ArrowDown } from "lucide-solid";
import type { useRunActions } from "~/api/mutations/runs";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import type { RunItem, RunLog } from "~/lib/runs/log";
import { RunApprovalCard } from "./RunApprovalCard";
import { RunItemView } from "./RunItemView";

type Props = {
  log: RunLog;
  live: boolean;
  canControl: boolean;
  actions: ReturnType<typeof useRunActions>;
};

/**
 * The event log. Follows new output while you are at the bottom; scrolling up pauses that, and a
 * "Latest" button jumps back.
 */
export function RunLogView(props: Props) {
  let box: HTMLDivElement | undefined;
  let content: HTMLDivElement | undefined;
  const [follow, setFollow] = createSignal(true);
  const toBottom = () => box?.scrollTo({ top: box.scrollHeight });
  const onScroll = () => box && setFollow(box.scrollHeight - box.scrollTop - box.clientHeight < 48);
  onMount(() => {
    const ro = new ResizeObserver(() => follow() && toBottom());
    if (content) ro.observe(content);
    onCleanup(() => ro.disconnect());
  });
  const filesOf = (itemId?: string) =>
    props.log.items
      .find((i): i is Extract<RunItem, { t: "files" }> => i.t === "files" && i.key === itemId)
      ?.changes.map((c) => c.path);
  const approve = props.actions.approve;
  return (
    <div class="relative min-h-0 flex-1">
      <div
        ref={(el) => (box = el)}
        onScroll={onScroll}
        class="h-full overflow-y-auto"
        aria-live="polite"
        aria-busy={props.live}
      >
        <div ref={(el) => (content = el)} class="flex flex-col gap-3 p-4">
          <Show when={props.log.items.length} fallback={<Waiting />}>
            <For each={props.log.items}>
              {(it) => (
                <Switch fallback={<RunItemView it={it} live={props.live} />}>
                  <Match when={it.t === "approval" && it}>
                    {(a) => (
                      <RunApprovalCard
                        it={a()}
                        files={filesOf(a().itemId)}
                        canAnswer={props.canControl}
                        busy={approve.isPending && approve.variables?.approvalId === a().id}
                        onAnswer={(decision) => approve.mutate({ approvalId: a().id, decision })}
                      />
                    )}
                  </Match>
                </Switch>
              )}
            </For>
          </Show>
        </div>
      </div>
      <Show when={!follow() && props.live}>
        <button
          onClick={() => (setFollow(true), toBottom())}
          class="absolute bottom-3 left-1/2 flex -translate-x-1/2 items-center gap-1 rounded-full border bg-background px-3 py-1 text-xs shadow-md hover:bg-accent"
        >
          <ArrowDown class="size-3" /> {t("runs.log.latest")}
        </button>
      </Show>
    </div>
  );
}

function Waiting() {
  return (
    <div class="flex flex-col gap-2" aria-label={t("runs.log.waiting")}>
      <Skeleton class="h-3 w-1/3" />
      <Skeleton class="h-3 w-2/3" />
      <Skeleton class="h-3 w-1/2" />
    </div>
  );
}
