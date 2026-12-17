import { For, Index, Show } from "solid-js";
import { Inbox } from "lucide-solid";
import { useMarkRead } from "~/api/mutations/inbox";
import { useNotifications } from "~/api/queries/inbox";
import { useIssues } from "~/api/queries/issues";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { NotificationRow } from "~/components/custom/inbox/NotificationRow";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";

/** "/inbox" — notifications pushed live over SSE/WebSocket; unread count also shows in the tab title. */
export default function InboxPage() {
  const s = useSession();
  const notes = useNotifications(s.wsId);
  const issues = useIssues(s.wsId);
  const read = useMarkRead();
  const ref = (issueId: string | null) => issues.data?.find((i) => i.id === issueId)?.identifier;
  const unread = () => notes.data?.filter((n) => !n.read_at).length ?? 0;
  usePageMeta(() => ({ title: t("routes.inbox"), crumbs: [] }));
  // A failure is toasted by useMarkRead itself.
  const markAll = () => read.mutate("all", { onSuccess: () => toast.success(t("inbox.allRead")) });
  return (
    <div class="flex flex-col">
      <div class="flex h-11 items-center border-b px-4 text-sm">
        <span class="text-muted-foreground" aria-live="polite">
          {t("inbox.unread", unread())}
        </span>
        <Button
          size="sm"
          variant="ghost"
          class="ml-auto"
          disabled={!unread() || read.isPending}
          onClick={markAll}
        >
          {t("inbox.markAllRead")}
        </Button>
      </div>
      <Show
        when={(notes.data?.length ?? 0) > 0}
        fallback={
          <Show
            when={!notes.isPending}
            fallback={
              <div class="flex flex-col" aria-busy="true">
                <Index each={Array(6)}>
                  {() => (
                    <div class="flex items-center gap-3 border-b px-4 py-3">
                      <Skeleton class="size-6 rounded-full" />
                      <Skeleton class="h-4 flex-1" />
                      <Skeleton class="h-3 w-12" />
                    </div>
                  )}
                </Index>
              </div>
            }
          >
            <EmptyState icon={<Inbox />} title={t("inbox.emptyTitle")} hint={t("inbox.emptyHint")} />
          </Show>
        }
      >
        <For each={notes.data}>{(n) => <NotificationRow n={n} issueRef={ref(n.issue_id)} />}</For>
      </Show>
    </div>
  );
}
