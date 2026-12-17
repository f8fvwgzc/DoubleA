import { createMemo, Match, Show, Switch } from "solid-js";
import { KanbanBoard } from "~/components/custom/board/KanbanBoard";
import { StatusList } from "~/components/custom/board/StatusList";
import { FilterBar } from "~/components/custom/filters/FilterBar";
import { IssueBoardSkeleton, IssueListSkeleton } from "~/components/custom/issue/IssueSkeleton";
import { LayoutToggle } from "~/components/custom/views/LayoutToggle";
import { ViewTabs } from "~/components/custom/views/ViewTabs";
import { Skeleton } from "~/components/ui/misc";
import { applyFilter, type WorkFilter } from "~/lib/workFilter";
import type { WorkLayout } from "~/stores/prefs";
import { useProjectCtx } from "../ProjectContext";
import { tabUrl } from "../projectTabs";
import { BoardNoMatch, WorkEmpty } from "./WorkEmpty";

const ROW = "flex shrink-0 items-center gap-2 border-b px-4";

/**
 * The work board of a project (R85), Linear-style: view tabs on top, the filter bar with the layout switch
 * under them, then the Kanban board (drag and drop) or the status list over the filtered project issues.
 * New issues from here get the project and its team.
 */
export function WorkSurface(props: {
  filter: WorkFilter;
  onFilter: (f: WorkFilter) => void;
  onReset: () => void;
  layout: WorkLayout;
  onLayout: (l: WorkLayout) => void;
  /** The saved view shown, if any (`/work/view/:viewId`). */
  viewId?: string;
}) {
  const ctx = useProjectCtx();
  const rows = createMemo(() => applyFilter(ctx.issues(), props.filter));
  const defaults = () => ({ projectId: ctx.project().id, teamId: ctx.project().team_id });
  return (
    <div class="flex min-h-0 flex-1 flex-col">
      {/* Its own row: "All issues", the project's saved views, Add view, and Save / Reset for a changed view. */}
      <ViewTabs
        projectId={ctx.project().id}
        teamId={ctx.project().team_id}
        base={tabUrl(ctx.base(), "work")}
        activeViewId={props.viewId}
        filter={props.filter}
        layout={props.layout}
        milestones={ctx.project().milestones}
        onReset={props.onReset}
      />
      <div class={ROW}>
        <div class="min-w-0 flex-1">
          <FilterBar
            filter={props.filter}
            onChange={props.onFilter}
            teamId={ctx.project().team_id}
            milestones={ctx.project().milestones}
          />
        </div>
        <LayoutToggle value={props.layout} onChange={props.onLayout} />
      </div>
      <Switch>
        <Match when={ctx.loading()}>
          {props.layout === "board" ? <IssueBoardSkeleton /> : <IssueListSkeleton />}
        </Match>
        <Match when={props.layout === "board"}>
          <Show when={ctx.issues().length > 0 && rows().length === 0}>
            <BoardNoMatch inView={!!props.viewId} onClear={props.onReset} />
          </Show>
          <KanbanBoard issues={rows()} defaults={defaults()} class="min-h-0 flex-1" />
        </Match>
        <Match when={rows().length === 0}>
          <WorkEmpty
            filtered={ctx.issues().length > 0}
            inView={!!props.viewId}
            onClear={props.onReset}
            defaults={defaults()}
          />
        </Match>
        <Match when={true}>
          <div class="min-h-0 flex-1 overflow-auto">
            <StatusList issues={rows()} defaults={defaults()} />
          </div>
        </Match>
      </Switch>
    </div>
  );
}

/** While a saved view loads for the first time: the two toolbar rows and a board. */
export function WorkSkeleton() {
  return (
    <div aria-busy="true" class="flex min-h-0 flex-1 flex-col">
      <div class={`${ROW} h-10`}>
        <Skeleton class="h-5 w-20" />
        <Skeleton class="h-5 w-24" />
      </div>
      <div class={`${ROW} h-10`}>
        <Skeleton class="h-5 w-16" />
        <Skeleton class="ml-auto h-6 w-16" />
      </div>
      <IssueBoardSkeleton />
    </div>
  );
}
