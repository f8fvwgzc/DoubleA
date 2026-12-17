import { createMemo, Match, Switch } from "solid-js";
import { A, useParams } from "@solidjs/router";
import { reason } from "~/api/mutations/feedback";
import { useViews } from "~/api/queries/views";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { useProjectCtx } from "~/components/custom/project/ProjectContext";
import { projectCrumbs, tabLabel, tabUrl } from "~/components/custom/project/projectTabs";
import { WorkSkeleton, WorkSurface } from "~/components/custom/project/work/WorkSurface";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { emptyFilter, fromViewFilters, workScope } from "~/lib/workFilter";
import { layoutOf, setLayout, type WorkLayout } from "~/stores/prefs";
import { useLayoutDraft, useWorkFilter } from "~/stores/workFilter";

/**
 * "/project/:id/work" and "/project/:id/work/view/:viewId" (R85): one route for both, so switching views
 * keeps the toolbar mounted. All issues: filter draft "project:<id>", layout saved in prefs. A saved view:
 * draft "view:<id>" starting from the view's filters and layout (both drafts until saved; Reset drops both).
 */
export default function ProjectWorkPage() {
  const params = useParams<{ viewId?: string }>();
  const s = useSession();
  const ctx = useProjectCtx();
  const views = useViews(s.wsId);
  const viewId = () => params.viewId;
  // Only this project's views (the ones its view tabs list); another project's view is "not found" here.
  const view = createMemo(() => {
    const id = viewId();
    const pid = ctx.project().id;
    return id ? views.data?.find((v) => v.id === id && v.project_id === pid) : undefined;
  });
  const scope = () => workScope(ctx.project().id, viewId());
  const [filter, setFilter, reset] = useWorkFilter(scope, () => {
    const v = view();
    return v ? fromViewFilters(v.filters) : emptyFilter();
  });
  // A saved view's layout change is a draft in the same per-scope store as its filters (ViewTabs offers
  // to save it); All issues keeps its layout in prefs.
  const [draftLayout, setDraftLayout] = useLayoutDraft(scope, () =>
    view()?.layout === "list" ? "list" : "board",
  );
  const layout = (): WorkLayout => (viewId() ? draftLayout() : layoutOf(scope()));
  const onLayout = (l: WorkLayout) => (viewId() ? setDraftLayout(l) : setLayout(scope(), l));
  usePageMeta(() => {
    const v = view();
    const crumbs = projectCrumbs(ctx.project(), ctx.team());
    const work = { label: tabLabel("work"), href: tabUrl(ctx.base(), "work") };
    return v ? { title: v.name, crumbs: [...crumbs, work] } : { title: tabLabel("work"), crumbs };
  });
  return (
    <Switch>
      <Match when={!viewId() || view()}>
        <WorkSurface
          filter={filter()}
          onFilter={setFilter}
          onReset={reset}
          layout={layout()}
          onLayout={onLayout}
          viewId={view()?.id}
        />
      </Match>
      {/* The list failed: the view may exist, so say why and offer a retry instead of "not found". */}
      <Match when={views.isError}>
        <EmptyState
          title={t("project.work.viewLoadFailed")}
          hint={reason(views.error)}
          action={
            <Button variant="outline" size="sm" onClick={() => void views.refetch()}>
              {t("common.retry")}
            </Button>
          }
        />
      </Match>
      {/* Offline with no cached list: the fetch waits for the network, so no endless skeleton. */}
      <Match when={views.fetchStatus === "paused" && !views.data}>
        <EmptyState title={t("project.work.viewOffline")} hint={t("project.work.viewOfflineHint")} />
      </Match>
      {/* Also while refetching: a view just added may not be in the cached list yet. */}
      <Match when={views.isPending || views.isFetching}>
        <WorkSkeleton />
      </Match>
      <Match when={true}>
        <EmptyState
          title={t("project.work.viewNotFound")}
          hint={t("project.work.viewNotFoundHint")}
          action={
            <A
              href={tabUrl(ctx.base(), "work")}
              class="rounded-sm text-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
            >
              {t("project.work.backToAll")}
            </A>
          }
        />
      </Match>
    </Switch>
  );
}
