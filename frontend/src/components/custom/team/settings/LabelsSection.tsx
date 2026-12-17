import { createSignal, For, Show } from "solid-js";
import { Plus } from "lucide-solid";
import { ApiError } from "~/api/client";
import { failed } from "~/api/mutations/feedback";
import { useTeamLabelWrites } from "~/api/mutations/labels";
import { useTeamLabels } from "~/api/queries/workspace";
import type { Label, Team } from "~/api/types";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { canManageTeam } from "~/lib/iterations";
import { useSession } from "~/lib/session";
import { confirm } from "~/stores/dialog";
import { FieldError } from "../../common/FieldError";
import { LabelRow } from "./LabelRow";

const why = (e: unknown) =>
  e instanceof ApiError && e.status === 409 ? t("iterations.labels.taken") : undefined;
const PALETTE = ["#ef4444", "#f59e0b", "#10b981", "#0ea5e9", "#6366f1", "#a855f7", "#ec4899", "#6b7280"];

/** Labels (R83): the team's own labels, editable by its owner and workspace admins; workspace labels below. */
export function LabelsSection(props: { team: Team }) {
  const s = useSession();
  const labels = useTeamLabels(() => props.team.id);
  const w = useTeamLabelWrites(() => props.team.id);
  const [name, setName] = createSignal("");
  const [color, setColor] = createSignal(PALETTE[0]!);
  const [error, setError] = createSignal<string>();
  const allowed = () => canManageTeam(s, props.team);
  const mine = () => (labels.data ?? []).filter((x) => x.team_id);
  const shared = () => (labels.data ?? []).filter((x) => !x.team_id);

  const add = async (e: Event) => {
    e.preventDefault();
    const v = name().trim();
    if (!v || w.create.isPending) return;
    try {
      await w.create.mutateAsync({ name: v, color: color() });
      setName("");
      setError();
      setColor(PALETTE[(PALETTE.indexOf(color()) + 1) % PALETTE.length]!);
    } catch (err) {
      const msg = why(err);
      if (msg) setError(msg);
      else failed(t("iterations.labels.failed"), err);
    }
  };
  const save = (lb: Label, body: { name?: string; color?: string }) =>
    w.update.mutateAsync({ id: lb.id, body }).catch((err) => {
      failed(why(err) ?? t("iterations.labels.failed"), err);
      throw err;
    });
  const remove = async (lb: Label) => {
    const yes = await confirm({
      title: t("iterations.labels.remove", lb.name),
      description: t("iterations.labels.confirmRemove", lb.name, lb.issue_count ?? 0),
      confirmLabel: t("iterations.labels.remove", lb.name),
      destructive: true,
    });
    if (yes) w.remove.mutateAsync(lb.id).catch((err) => failed(t("iterations.labels.failed"), err));
  };

  return (
    <div class="flex flex-col gap-6">
      <p class="text-sm text-muted-foreground">{t("iterations.labels.intro")}</p>
      <section class="flex flex-col gap-2" aria-labelledby="team-labels-h">
        <h3 id="team-labels-h" class="text-sm font-medium">
          {t("iterations.labels.team")}
        </h3>
        <Show when={!labels.isPending} fallback={<Skeleton class="h-24" />}>
          <ul class="rounded-md border px-2">
            <For
              each={mine()}
              fallback={<li class="py-3 text-sm text-muted-foreground">{t("iterations.labels.none")}</li>}
            >
              {(lb) => (
                <LabelRow
                  label={lb}
                  editable={allowed()}
                  onSave={(b) => save(lb, b)}
                  onDelete={() => void remove(lb)}
                />
              )}
            </For>
          </ul>
        </Show>
        <Show when={allowed()}>
          <form class="flex items-center gap-2" onSubmit={add}>
            <input
              type="color"
              class="size-8 shrink-0 cursor-pointer rounded-md border bg-transparent p-1"
              aria-label={t("iterations.labels.color", name() || t("iterations.labels.name"))}
              value={color()}
              onInput={(e) => setColor(e.currentTarget.value)}
            />
            <Input
              class="max-w-xs"
              maxLength={80}
              placeholder={t("iterations.labels.name")}
              aria-label={t("iterations.labels.name")}
              aria-invalid={error() ? true : undefined}
              value={name()}
              onInput={(e) => (setName(e.currentTarget.value), setError())}
            />
            <Button type="submit" variant="outline" disabled={!name().trim() || w.create.isPending}>
              <Plus aria-hidden="true" />
              {w.create.isPending ? t("iterations.labels.adding") : t("iterations.labels.add")}
            </Button>
          </form>
          <FieldError id="team-label-error" alert message={error()} />
        </Show>
      </section>
      <section class="flex flex-col gap-2" aria-labelledby="ws-labels-h">
        <h3 id="ws-labels-h" class="text-sm font-medium">
          {t("iterations.labels.workspace")}
        </h3>
        <ul class="rounded-md border px-2">
          <For each={shared()}>{(lb) => <LabelRow label={lb} editable={false} />}</For>
        </ul>
      </section>
    </div>
  );
}
