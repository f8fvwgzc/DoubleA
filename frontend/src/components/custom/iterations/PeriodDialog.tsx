import { createEffect, createSignal, createUniqueId, on, Show } from "solid-js";
import { createStore } from "solid-js/store";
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
import { Input, Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { addDays, iterationName, todayIso } from "~/lib/iterations";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { FieldError } from "../common/FieldError";
import { FormField } from "../team/FormField";

export type PeriodTarget = { mode: "create"; after?: string } | { mode: "edit"; iteration: Iteration } | null;

/**
 * Create or edit a period (R84): start, end, optional goal. A new one starts the day after the latest
 * iteration by default and lasts two weeks. The server refuses overlaps (409); its reason is shown here.
 */
export function PeriodDialog(props: {
  target: PeriodTarget;
  writes: ReturnType<typeof useIterationWrites>;
  onDone: () => void;
}) {
  const [form, setForm] = createStore({ start: "", end: "", goal: "" });
  const [error, setError] = createSignal<string>();
  const ids = {
    start: createUniqueId(),
    end: createUniqueId(),
    goal: createUniqueId(),
    err: createUniqueId(),
  };
  const editing = () => (props.target?.mode === "edit" ? props.target.iteration : undefined);
  const busy = () =>
    props.writes.create.isPending || props.writes.update.isPending || props.writes.remove.isPending;
  createEffect(
    on(
      () => props.target,
      (tg) => {
        setError();
        if (!tg) return;
        if (tg.mode === "edit")
          return setForm({
            start: tg.iteration.starts_on,
            end: tg.iteration.ends_on,
            goal: tg.iteration.goal ?? "",
          });
        const start = tg.after && tg.after >= todayIso() ? addDays(tg.after, 1) : todayIso();
        setForm({ start, end: addDays(start, 13), goal: "" });
      },
    ),
  );
  const fail = (e: unknown) => {
    if (e instanceof ApiError && (e.status === 409 || e.status === 422)) setError(e.message);
    else failed(t("iterations.period.failed"), e);
  };

  const submit = async (e: Event) => {
    e.preventDefault();
    if (busy()) return;
    if (!form.start || !form.end) return setError(t("iterations.period.required"));
    if (form.end < form.start) return setError(t("iterations.period.endBeforeStart"));
    const body = { starts_on: form.start, ends_on: form.end, goal: form.goal.trim() || null };
    try {
      const it = editing();
      if (it) await props.writes.update.mutateAsync({ id: it.id, body });
      else
        toast.success(
          t("iterations.period.created", iterationName(await props.writes.create.mutateAsync(body))),
        );
      props.onDone();
    } catch (err) {
      fail(err);
    }
  };
  const remove = async () => {
    const it = editing();
    if (!it) return;
    const yes = await confirm({
      title: t("iterations.period.remove"),
      description: t("iterations.period.confirmRemove", iterationName(it)),
      confirmLabel: t("iterations.period.remove"),
      destructive: true,
    });
    if (!yes) return;
    try {
      await props.writes.remove.mutateAsync(it.id);
      props.onDone();
    } catch (err) {
      fail(err);
    }
  };

  return (
    <Dialog open={!!props.target} onOpenChange={(o) => !o && props.onDone()}>
      <DialogContent>
        <form class="flex flex-col gap-4" onSubmit={submit} aria-busy={busy()}>
          <DialogHeader>
            <DialogTitle>
              {editing()
                ? t("iterations.period.edit", iterationName(editing()!))
                : t("iterations.period.create")}
            </DialogTitle>
            <DialogDescription>{t("iterations.period.desc")}</DialogDescription>
          </DialogHeader>
          <div class="grid gap-4 sm:grid-cols-2">
            <FormField for={ids.start} errorId={`${ids.start}-e`} label={t("iterations.period.start")}>
              <Input
                id={ids.start}
                type="date"
                required
                disabled={editing()?.state === "current" || editing()?.state === "awaiting_closure"}
                value={form.start}
                onInput={(e) => (setForm("start", e.currentTarget.value), setError())}
              />
            </FormField>
            <FormField for={ids.end} errorId={`${ids.end}-e`} label={t("iterations.period.end")}>
              <Input
                id={ids.end}
                type="date"
                required
                min={form.start}
                value={form.end}
                onInput={(e) => (setForm("end", e.currentTarget.value), setError())}
              />
            </FormField>
          </div>
          <FormField for={ids.goal} errorId={`${ids.goal}-e`} label={t("iterations.period.goal")}>
            <Textarea
              id={ids.goal}
              rows={3}
              maxLength={2000}
              placeholder={t("iterations.period.goalPlaceholder")}
              value={form.goal}
              onInput={(e) => setForm("goal", e.currentTarget.value)}
            />
          </FormField>
          <FieldError id={ids.err} alert message={error()} />
          <DialogFooter class="gap-2 sm:justify-between">
            <Show when={editing()?.state === "planned"} fallback={<span />}>
              <Button type="button" variant="ghost" class="text-destructive" onClick={() => void remove()}>
                {t("iterations.period.remove")}
              </Button>
            </Show>
            <div class="flex gap-2">
              <Button type="button" variant="outline" onClick={() => props.onDone()}>
                {t("common.cancel")}
              </Button>
              <Button type="submit" disabled={busy()}>
                {editing()
                  ? busy()
                    ? t("iterations.period.saving")
                    : t("iterations.period.save")
                  : busy()
                    ? t("iterations.period.submitting")
                    : t("iterations.period.submit")}
              </Button>
            </div>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
