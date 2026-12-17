import { createEffect, createMemo, For, Show, type ParentProps } from "solid-js";
import { A, useLocation, useNavigate, useParams } from "@solidjs/router";
import { CircleAlert } from "lucide-solid";
import { reason } from "~/api/mutations/feedback";
import { useIssues } from "~/api/queries/issues";
import { useProjects } from "~/api/queries/workspace";
import { isClosed } from "~/api/types";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { IssueListSkeleton } from "~/components/custom/issue/IssueSkeleton";
import { RouteBoundary } from "~/components/custom/layout/RouteBoundary";
import { ProjectProvider } from "~/components/custom/project/ProjectContext";
import { ProjectTabBar } from "~/components/custom/project/ProjectTabBar";
import { projectCrumbs, subPathOf, tabLabel, tabOf } from "~/components/custom/project/projectTabs";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { isUuid, projectUrl, slugIdOf, teamUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { useNewIssueScope } from "~/stores/newIssueScope";

/**
 * "/project/:id/*" (R79, R85): resolves the project once (`<name-slug>-<slug_id>`, or an old uuid link),
 * shows its header and tab bar, and renders the active tab (a nested route) with the project in context.
 */
export default function ProjectLayout(props: ParentProps) {
  const params = useParams();
  const loc = useLocation();
  const navigate = useNavigate();
  const s = useSession();
  const l = useLookup();
  const issues = useIssues(s.wsId);
  const projects = useProjects(s.wsId); // same cache entry as the lookup; only read for its loading state
  const ref = () => params.id ?? "";
  const project = () => (isUuid(ref()) ? l.project(ref()) : l.projectBySlug(slugIdOf(ref())));
  const base = () => {
    const p = project();
    return p ? projectUrl(p) : `/project/${ref()}`;
  };
  // An old /project/<uuid> link, or a renamed project: move to the public URL without a history entry,
  // keeping the tab and anything under it (`/work/view/<id>`, `/calendar/2026-12`) and the query.
  createEffect(() => {
    const p = project();
    if (p && projectUrl(p) !== `/project/${ref()}`)
      navigate(projectUrl(p) + subPathOf(loc.pathname) + loc.search + loc.hash, { replace: true });
  });
  const team = () => l.team(project()?.team_id);
  // Hotkey C and the sidebar's New issue put the issue in this project, on every tab (like Linear).
  useNewIssueScope(() => {
    const p = project();
    return p ? { projectId: p.id, teamId: p.team_id } : undefined;
  });
  const rows = createMemo(() => {
    const id = project()?.id;
    return id ? (issues.data ?? []).filter((i) => i.project_id === id) : [];
  });
  const open = () => rows().filter((i) => !isClosed(i.status)).length;
  const failed = () => issues.isError && !issues.data;
  const retry = () => void issues.refetch();
  // Overview: "Projects / Team / <Project>". Other tabs: "Projects / Team / Project / <Tab>". A tab page may
  // push its own meta on top (a saved view shows its name).
  usePageMeta(() => {
    const p = project();
    if (!p)
      return {
        title: t("issues.project.fallback"),
        crumbs: [{ label: t("routes.projects"), href: "/projects" }],
      };
    const tab = tabOf(loc.pathname);
    const crumbs = projectCrumbs(p, team());
    return tab === "overview"
      ? { title: p.name, crumbs: crumbs.slice(0, -1) }
      : { title: tabLabel(tab), crumbs };
  });
  return (
    <Show
      when={project()}
      fallback={
        <Show
          when={projects.isPending}
          fallback={
            <EmptyState
              title={t("issues.project.notFound")}
              hint={t("project.layout.notFoundHint")}
              action={
                <A href="/projects" class="text-sm font-medium underline-offset-4 hover:underline">
                  {t("project.layout.allProjects")}
                </A>
              }
            />
          }
        >
          <LayoutSkeleton />
        </Show>
      }
    >
      {(p) => (
        <ProjectProvider
          value={{
            project: p,
            team,
            issues: rows,
            loading: () => issues.isPending,
            error: failed,
            retry,
            base,
          }}
        >
          <div class="flex h-full min-h-0 flex-col">
            <header class="flex shrink-0 flex-col gap-1 border-b px-4 pt-3">
              <div class="flex min-w-0 items-center gap-2">
                <span
                  aria-hidden="true"
                  class="size-3.5 shrink-0 rounded-sm"
                  style={{ background: p().color }}
                />
                <h1 class="truncate text-base font-semibold">{p().name}</h1>
                <Show when={team()}>
                  {(tm) => (
                    <A
                      href={teamUrl(tm().key)}
                      class="shrink-0 rounded-sm text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {tm().name}
                    </A>
                  )}
                </Show>
              </div>
              <ProjectTabBar base={base()} open={open()} counting={issues.isPending || failed()} />
            </header>
            <div class="flex min-h-0 flex-1 flex-col overflow-auto">
              <RouteBoundary>
                <Show when={!failed()} fallback={<IssuesFailed error={issues.error} onRetry={retry} />}>
                  {props.children}
                </Show>
              </RouteBoundary>
            </div>
          </div>
        </ProjectProvider>
      )}
    </Show>
  );
}

/** The issue list failed with nothing cached: why, and Retry (in place of every tab). */
function IssuesFailed(props: { error: unknown; onRetry: () => void }) {
  return (
    <EmptyState
      icon={<CircleAlert />}
      title={t("project.layout.loadFailed")}
      hint={reason(props.error)}
      action={
        <Button variant="outline" size="sm" onClick={() => props.onRetry()}>
          {t("common.retry")}
        </Button>
      }
    />
  );
}

const TAB_WIDTHS = ["w-16", "w-24", "w-16", "w-14", "w-24"];

/** First load with no cached project list: header, tab bar and a few rows. */
function LayoutSkeleton() {
  return (
    <div aria-busy="true" class="flex flex-col">
      <span class="sr-only">{t("routes.loading")}</span>
      <div class="flex flex-col gap-3 border-b px-4 pt-4 pb-2.5">
        <Skeleton class="h-5 w-48" />
        <div class="flex gap-4">
          <For each={TAB_WIDTHS}>{(w) => <Skeleton class={`h-4 ${w}`} />}</For>
        </div>
      </div>
      <IssueListSkeleton rows={5} />
    </div>
  );
}
