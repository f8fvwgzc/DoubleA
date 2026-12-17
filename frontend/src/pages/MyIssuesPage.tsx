import { For, Match, Switch } from "solid-js";
import { A, useParams } from "@solidjs/router";
import { CircleUser } from "lucide-solid";
import { useIssues } from "~/api/queries/issues";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { IssueList } from "~/components/custom/issue/IssueList";
import { IssueListSkeleton } from "~/components/custom/issue/IssueSkeleton";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";

type Tab = "assigned" | "created";
const TABS: Tab[] = ["assigned", "created"];
const myIssuesUrl = (x: Tab) => `/my-issues/${x}`;

/**
 * "/my-issues/:tab?" — Linear's My issues: assigned to me / created by me, each tab a path (R85):
 * `/my-issues/assigned` ("/" and "/my-issues" redirect there), `/my-issues/created`. From the local cache.
 */
export default function MyIssuesPage() {
  const params = useParams<{ tab?: string }>();
  const s = useSession();
  const issues = useIssues(s.wsId);
  const tab = (): Tab => (params.tab === "created" ? "created" : "assigned");
  const me = () => s.me()?.user.id;
  const rows = () =>
    (issues.data ?? []).filter((i) =>
      tab() === "assigned" ? i.assignee_id === me() : i.creator_id === me(),
    );
  usePageMeta(() => ({ title: t("routes.myIssues"), crumbs: [] }));
  const tabClass = (x: Tab) =>
    cn(
      "rounded-md border px-2.5 py-1 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
      tab() === x ? "bg-accent font-medium" : "border-transparent text-muted-foreground",
    );
  return (
    <div class="flex flex-col">
      <nav aria-label={t("views.nav")} class="flex h-11 items-center gap-1 border-b px-4">
        <For each={TABS}>
          {(x) => (
            <A href={myIssuesUrl(x)} end class={tabClass(x)}>
              {t(`issues.my.${x}`)}
            </A>
          )}
        </For>
      </nav>
      <Switch>
        <Match when={issues.isPending}>
          <IssueListSkeleton />
        </Match>
        <Match when={rows().length === 0}>
          <EmptyState
            icon={<CircleUser />}
            title={t("issues.my.emptyTitle")}
            hint={tab() === "assigned" ? t("issues.my.emptyAssigned") : t("issues.my.emptyCreated")}
          />
        </Match>
        <Match when={true}>
          <IssueList issues={rows()} defaults={{ assigneeId: tab() === "assigned" ? me() : undefined }} />
        </Match>
      </Switch>
    </div>
  );
}
