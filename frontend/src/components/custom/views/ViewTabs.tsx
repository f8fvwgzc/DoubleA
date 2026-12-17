import { A } from "@solidjs/router";
import { createMemo, createSignal, For, Show } from "solid-js";
import { Plus, Users } from "lucide-solid";
import { useUpdateView, viewIn } from "~/api/mutations/views";
import { useViews } from "~/api/queries/views";
import type { ViewOut } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { fromViewFilters, isEmptyFilter, sameFilter, toViewFilters, workScope } from "~/lib/workFilter";
import type { WorkFilter } from "~/lib/workFilter";
import { toast } from "~/stores/toast";
import { clearWorkFilter } from "~/stores/workFilter";
import { AddViewDialog } from "./AddViewDialog";
import { ViewMenu } from "./ViewMenu";

const tab = (on: boolean) =>
  cn(
    "inline-flex h-7 shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
    on
      ? "bg-accent font-medium text-foreground"
      : "border-transparent text-muted-foreground hover:bg-accent/50 hover:text-foreground",
  );
const small = "h-7 px-2.5 text-xs";

/**
 * A project's work board views (R85), like Linear: "All issues" (`base`), then the project's saved views
 * (shared, or the caller's own) at `base/view/<id>`, then "Add view". When the open view's filters or
 * layout differ from what it saved, its owner (or a workspace admin) gets "Save" and anyone who may
 * create views "Save as new view". `onReset`, when given, adds "Reset" (back to the saved filters).
 */
export function ViewTabs(props: {
  projectId: string;
  teamId: string;
  base: string;
  activeViewId?: string;
  filter: WorkFilter;
  layout: "board" | "list";
  milestones?: { id: string; name: string }[];
  onReset?: () => void;
}) {
  const s = useSession();
  const views = useViews(s.wsId);
  const update = useUpdateView();
  const me = () => s.me()?.user.id;
  const list = createMemo(() =>
    (views.data ?? []).filter((v) => v.project_id === props.projectId && (v.shared || v.owner_id === me())),
  );
  // Tabs keyed by id, not by object: saving, sharing or editing a view replaces its row in the cache, and
  // that must not remount its tab and "…" menu (focus would drop to <body>).
  const ids = createMemo(() => list().map((v) => v.id));
  const byId = createMemo(() => new Map(list().map((v) => [v.id, v])));
  const active = () => (props.activeViewId ? byId().get(props.activeViewId) : undefined);
  const canCreate = () => !s.readOnly() && s.can("view.create");
  const canEdit = (v: ViewOut) => !s.readOnly() && (v.owner_id === me() || s.can("workspace.update"));
  const dirty = () => {
    const v = active();
    return !!v && (v.layout !== props.layout || !sameFilter(fromViewFilters(v.filters), props.filter));
  };
  /** A filtered "All issues" can be kept as a view straight away. */
  const savable = () => !props.activeViewId && !isEmptyFilter(props.filter);
  const [open, setOpen] = createSignal(false);
  const [editing, setEditing] = createSignal<ViewOut>();
  const openDialog = (v?: ViewOut) => {
    setEditing(v);
    setOpen(true);
  };
  const save = () => {
    const v = active();
    if (!v) return;
    const { filter, layout } = props;
    const body = viewIn(v, { filters: toViewFilters(filter), layout });
    update
      .mutateAsync({ id: v.id, body })
      .then(() => {
        // Saved: the drafts are the view now (unless they changed again while it saved).
        if (sameFilter(props.filter, filter) && props.layout === layout)
          clearWorkFilter(workScope(props.projectId, v.id));
        toast.success(t("views.saved"));
      })
      .catch(() => undefined); // the hook already showed why
  };

  return (
    <div class="flex h-10 min-w-0 items-center gap-1 border-b px-4">
      <nav aria-label={t("views.nav")} class="flex min-w-0 items-center gap-1 overflow-x-auto p-0.5">
        <A href={props.base} end class={tab(!props.activeViewId)}>
          {t("views.all")}
        </A>
        <For each={ids()}>
          {(id) => (
            <Show when={byId().get(id)}>
              {(v) => (
                <div class="flex shrink-0 items-center">
                  <A
                    href={`${props.base}/view/${id}`}
                    class={tab(id === props.activeViewId)}
                    title={v().description ?? undefined}
                  >
                    <Show when={v().shared}>
                      <Users aria-hidden="true" class="size-3 text-muted-foreground" />
                      <span class="sr-only">{t("views.sharedSr")}</span>
                    </Show>
                    <span class="max-w-40 truncate">{v().name}</span>
                  </A>
                  <Show when={id === props.activeViewId && canEdit(v())}>
                    <ViewMenu view={v()} active base={props.base} onEdit={() => openDialog(v())} />
                  </Show>
                </div>
              )}
            </Show>
          )}
        </For>
      </nav>
      <Show when={canCreate()}>
        <button
          type="button"
          class="inline-flex h-7 shrink-0 items-center gap-1 rounded-md px-2 text-xs text-muted-foreground outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
          onClick={() => openDialog()}
        >
          <Plus class="size-3.5" />
          {t("views.add")}
        </button>
      </Show>
      <div class="ml-auto flex shrink-0 items-center gap-1">
        <Show when={dirty()}>
          <span class="mr-1 text-xs text-muted-foreground">{t("views.changed")}</span>
          <Show when={props.onReset}>
            <Button variant="ghost" size="sm" class={small} onClick={() => props.onReset?.()}>
              {t("views.reset")}
            </Button>
          </Show>
          <Show when={canCreate()}>
            <Button variant="outline" size="sm" class={small} onClick={() => openDialog()}>
              {t("views.saveAsNew")}
            </Button>
          </Show>
          <Show when={active() && canEdit(active()!)}>
            <Button size="sm" class={small} onClick={save}>
              {t("views.save")}
            </Button>
          </Show>
        </Show>
        <Show when={savable() && canCreate()}>
          <Button variant="outline" size="sm" class={small} onClick={() => openDialog()}>
            {t("views.saveAsView")}
          </Button>
        </Show>
      </div>
      <AddViewDialog
        open={open()}
        onOpenChange={setOpen}
        projectId={props.projectId}
        teamId={props.teamId}
        base={props.base}
        filter={props.filter}
        layout={props.layout}
        milestones={props.milestones}
        view={editing()}
        from={workScope(props.projectId, props.activeViewId)}
      />
    </div>
  );
}
