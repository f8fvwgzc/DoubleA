import { Match, Show, Switch } from "solid-js";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { openNewIssue, type NewIssueDefaults } from "~/components/custom/issue/NewIssueDialog";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";

/**
 * The List layout with nothing to show: either the filters hide every issue (offer to clear them on
 * "All issues"; a saved view keeps its own), or the project has no issues yet (offer "New issue", which
 * starts in Backlog like every issue, R85).
 */
export function WorkEmpty(props: {
  filtered: boolean;
  inView: boolean;
  onClear: () => void;
  defaults: NewIssueDefaults;
}) {
  const s = useSession();
  return (
    <Switch>
      <Match when={props.filtered}>
        <EmptyState
          title={props.inView ? t("project.work.noMatchView") : t("project.work.noMatch")}
          hint={t("project.work.noMatchHint")}
          action={
            <Show when={!props.inView}>
              <Button variant="outline" size="sm" onClick={() => props.onClear()}>
                {t("project.work.clearFilters")}
              </Button>
            </Show>
          }
        />
      </Match>
      <Match when={true}>
        <EmptyState
          title={t("project.work.empty")}
          hint={t("project.work.emptyHint")}
          action={
            <Show when={!s.readOnly()}>
              <Button size="sm" onClick={() => openNewIssue(props.defaults)}>
                {t("project.work.newIssue")}
              </Button>
            </Show>
          }
        />
      </Match>
    </Switch>
  );
}

/**
 * The Board layout when the filters hide every issue: its seven columns stay (they are drop targets), and
 * this thin row above them says why, with Clear filters on All issues (a saved view has Reset in its tabs).
 */
export function BoardNoMatch(props: { inView: boolean; onClear: () => void }) {
  return (
    <div class="flex h-9 shrink-0 items-center gap-2 border-b px-4 text-xs text-muted-foreground">
      {/* <output>: a polite live region, so screen readers hear why the columns are empty. */}
      <output>{props.inView ? t("project.work.noMatchView") : t("project.work.noMatch")}</output>
      <Show when={!props.inView}>
        <Button variant="ghost" size="sm" class="h-6 px-2 text-xs" onClick={() => props.onClear()}>
          {t("project.work.clearFilters")}
        </Button>
      </Show>
    </div>
  );
}
