import { createEffect, createSignal, For, on, Show } from "solid-js";
import { ApiError } from "~/api/client";
import { failed } from "~/api/mutations/feedback";
import type { useIterationWrites } from "~/api/mutations/iterations";
import type { Iteration } from "~/api/types";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "~/components/ui/dialog";
import { t } from "~/i18n";
import { fmtSpan, iterationName, openIterations } from "~/lib/iterations";
import { toast } from "~/stores/toast";
import { FieldError } from "../common/FieldError";

/**
 * Review to close (R84): unfinished issues (not Done or Canceled) go to the next iteration, another open one,
 * or back to no iteration; then the iteration is closed.
 */
export function CloseIterationDialog(props: {
  iteration: Iteration | null;
  all: Iteration[];
  writes: ReturnType<typeof useIterationWrites>;
  onDone: () => void;
}) {
  const [dest, setDest] = createSignal("next");
  const [error, setError] = createSignal<string>();
  const later = () => openIterations(props.all).filter((i) => i.id !== props.iteration?.id);
  const next = () => later().find((i) => props.iteration && i.starts_on > props.iteration.ends_on);
  const others = () => later().filter((i) => i.id !== next()?.id);
  const left = () => (props.iteration?.issue_count ?? 0) - (props.iteration?.done_count ?? 0);
  createEffect(
    on(
      () => props.iteration?.id,
      () => (setDest(next() ? "next" : "backlog"), setError()),
    ),
  );

  const submit = async (e: Event) => {
    e.preventDefault();
    const it = props.iteration;
    if (!it || props.writes.close.isPending) return;
    try {
      const r = await props.writes.close.mutateAsync({ id: it.id, body: { destination: dest() } });
      toast.success(t("iterations.close.done", iterationName(it), r.moved));
      props.onDone();
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) setError(t("iterations.close.noNext"));
      else failed(t("iterations.close.failed"), err);
    }
  };
  const Option = (o: { value: string; label: string; hint?: string; disabled?: boolean }) => (
    <label class="flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 text-sm has-[:checked]:border-primary has-[:disabled]:cursor-not-allowed has-[:disabled]:opacity-50">
      <input
        type="radio"
        name="iteration-destination"
        value={o.value}
        checked={dest() === o.value}
        disabled={o.disabled}
        onChange={() => (setDest(o.value), setError())}
      />
      <span class="flex-1">{o.label}</span>
      <Show when={o.hint}>
        <span class="text-xs text-muted-foreground tabular-nums">{o.hint}</span>
      </Show>
    </label>
  );

  return (
    <Dialog open={!!props.iteration} onOpenChange={(o) => !o && props.onDone()}>
      <DialogContent>
        <Show when={props.iteration}>
          {(it) => (
            <form class="flex flex-col gap-4" onSubmit={submit} aria-busy={props.writes.close.isPending}>
              <DialogHeader>
                <DialogTitle>{t("iterations.close.title", iterationName(it()))}</DialogTitle>
                <DialogDescription>{t("iterations.close.desc", left())}</DialogDescription>
              </DialogHeader>
              <fieldset class="flex flex-col gap-2">
                <legend class="mb-2 text-sm font-medium">{t("iterations.close.to")}</legend>
                <Option
                  value="next"
                  label={
                    next()
                      ? `${t("iterations.close.next")}: ${iterationName(next()!)}`
                      : t("iterations.close.next")
                  }
                  hint={next() && fmtSpan(next()!.starts_on, next()!.ends_on)}
                  disabled={!next()}
                />
                <For each={others()}>
                  {(o) => (
                    <Option value={o.id} label={iterationName(o)} hint={fmtSpan(o.starts_on, o.ends_on)} />
                  )}
                </For>
                <Option value="backlog" label={t("iterations.close.backlog")} />
              </fieldset>
              <FieldError id="close-iteration-error" alert message={error()} />
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => props.onDone()}>
                  {t("common.cancel")}
                </Button>
                <Button type="submit" disabled={props.writes.close.isPending}>
                  {props.writes.close.isPending
                    ? t("iterations.close.submitting")
                    : t("iterations.close.submit")}
                </Button>
              </DialogFooter>
            </form>
          )}
        </Show>
      </DialogContent>
    </Dialog>
  );
}
