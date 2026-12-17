import { Match, Show, Switch } from "solid-js";
import { useParams } from "@solidjs/router";
import { useIssues } from "~/api/queries/issues";
import { useTeams } from "~/api/queries/workspace";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { KanbanBoard } from "~/components/custom/board/KanbanBoard";
import { StatusList } from "~/components/custom/board/StatusList";
import { IssueBoardSkeleton, IssueListSkeleton } from "~/components/custom/issue/IssueSkeleton";
import {
  applyFilter,
  IssueToolbar,
  type IssueFilter,
  type Layout,
} from "~/components/custom/issue/IssueToolbar";
import { ui } from "~/config/ui";
import { t } from "~/i18n";
import { teamUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { useNewIssueScope } from "~/stores/newIssueScope";
import { setLayout } from "~/stores/prefs";

/**
 * "/team/:key/:tab?" — a team's issues as list or board. The All / Active / Backlog tabs are paths (R85):
 * `/team/ENG`, `/team/ENG/active`, `/team/ENG/backlog`. The layout is kept per team in prefs.
 */
export default function TeamIssuesPage() {
  const params = useParams<{ key: string; tab?: string }>();
  const s = useSession();
  const l = useLookup();
  const issues = useIssues(s.wsId);
  const teams = useTeams(s.wsId); // same cache entry as the lookup; only read for its loading state
  const team = () => l.teams().find((x) => x.key === params.key);
  const filter = (): IssueFilter =>
    params.tab === "active" || params.tab === "backlog" ? params.tab : "all";
  const scope = () => `team:${team()?.id ?? params.key}`;
  const layout = (): Layout => ui.layouts[scope()] ?? ui.defaultLayout;
  // Hotkey C and the sidebar's New issue put the issue in this team.
  useNewIssueScope(() => {
    const tm = team();
    return tm ? { teamId: tm.id } : undefined;
  });
  const rows = () =>
    applyFilter(
      (issues.data ?? []).filter((i) => i.team_id === team()?.id),
      filter(),
    );
  usePageMeta(() => ({
    title: t("issues.title"),
    crumbs: [{ label: team()?.name ?? params.key ?? "", href: teamUrl(params.key) }],
  }));
  const skeleton = () => (layout() === "board" ? <IssueBoardSkeleton /> : <IssueListSkeleton />);
  return (
    <Show
      when={team()}
      fallback={
        <Show
          when={teams.isPending}
          fallback={
            <EmptyState
              title={t("issues.team.notFound")}
              hint={t("issues.team.notFoundHint", params.key ?? "")}
            />
          }
        >
          {skeleton()}
        </Show>
      }
    >
      {(tm) => (
        <div class="flex h-full flex-col">
          <IssueToolbar
            filter={filter()}
            hrefOf={(f) => teamUrl(params.key, f)}
            layout={layout()}
            onLayout={(v) => setLayout(scope(), v)}
            count={rows().length}
          />
          <Switch>
            <Match when={issues.isPending}>{skeleton()}</Match>
            <Match when={layout() === "board"}>
              <KanbanBoard issues={rows()} defaults={{ teamId: tm().id }} class="min-h-0 flex-1" />
            </Match>
            <Match when={rows().length === 0}>
              <EmptyState title={t("issues.team.empty")} hint={t("issues.team.emptyHint")} />
            </Match>
            <Match when={true}>
              <StatusList issues={rows()} defaults={{ teamId: tm().id }} />
            </Match>
          </Switch>
        </div>
      )}
    </Show>
  );
}
