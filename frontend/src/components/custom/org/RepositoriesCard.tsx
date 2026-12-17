import { createSignal, For, Show } from "solid-js";
import { GitBranch, Network, RefreshCw, Trash2 } from "lucide-solid";
import { failed } from "~/api/mutations/feedback";
import { useRepoActions } from "~/api/mutations/org";
import { useRepositories } from "~/api/queries/org";
import type { Repository } from "~/api/types";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "~/components/ui/card";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { confirm } from "~/stores/dialog";
import { toast } from "~/stores/toast";
import { ConnectRepoForm } from "./ConnectRepoForm";
import { RepoOverview } from "./RepoOverview";

const TONE = { ready: "secondary", error: "destructive", indexing: "outline", pending: "outline" } as const;

function RepoRow(props: { repo: Repository; manage: boolean; open: boolean; onToggle: () => void }) {
  const a = useRepoActions();
  const r = () => props.repo;
  // mutateAsync, not mutate() callbacks: the list refresh remounts this row (new objects) and drops them.
  const sync = () => {
    const name = r().full_name;
    a.sync.mutateAsync(r().id).then(
      () => toast.info(t("org.repos.syncing", name)),
      (e: unknown) => failed(t("sync.failed.repoSync", name), e),
    );
  };
  const remove = async () => {
    const name = r().full_name;
    const ok = await confirm({
      title: t("org.repos.removeTitle", name),
      description: t("org.repos.removeDesc"),
      confirmLabel: t("org.remove"),
      destructive: true,
    });
    if (!ok) return;
    a.remove.mutateAsync(r().id).then(
      () => toast.success(t("org.repos.removed")),
      (e: unknown) => failed(t("sync.failed.repoRemove", name), e),
    );
  };
  return (
    <li class="flex flex-col gap-2 border-b py-3 last:border-0">
      <div class="flex items-center gap-3">
        <GitBranch class="size-4 text-muted-foreground" />
        <div class="min-w-0 flex-1">
          <p class="truncate text-sm font-medium">{r().full_name}</p>
          <p class="truncate text-xs text-muted-foreground">
            {t(`org.repos.${r().provider}`)} ·{" "}
            {r().head_sha ? r().head_sha!.slice(0, 10) : t("org.repos.notIndexed")}
            {r().status_detail ? ` · ${r().status_detail}` : ""}
          </p>
        </div>
        <Badge variant={TONE[r().status]}>{t(`org.repos.status.${r().status}`)}</Badge>
        <Button variant="ghost" size="sm" aria-expanded={props.open} onClick={props.onToggle}>
          <Network /> {t("org.repos.report")}
        </Button>
        <Show when={props.manage}>
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("org.repos.sync", r().full_name)}
            disabled={r().status === "indexing" || a.sync.isPending}
            onClick={sync}
          >
            <RefreshCw class={r().status === "indexing" ? "animate-spin" : ""} />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={t("org.repos.removeLabel", r().full_name)}
            disabled={a.remove.isPending}
            onClick={remove}
          >
            <Trash2 />
          </Button>
        </Show>
      </div>
      <Show when={props.open}>
        <RepoOverview repo={r().id} />
      </Show>
    </li>
  );
}

/** Repositories the context graph indexes: tree-sitter code graph + dependencies + graph report. */
export function RepositoriesCard() {
  const s = useSession();
  const repos = useRepositories(s.wsId);
  const [open, setOpen] = createSignal<string>();
  const manage = () => s.can("repository.manage");
  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("org.repos.title")}</CardTitle>
        <CardDescription>{t("org.repos.desc")}</CardDescription>
      </CardHeader>
      <CardContent class="flex flex-col gap-4">
        <Show when={manage()}>
          <ConnectRepoForm />
        </Show>
        <Show
          // isSuccess first: reading .data while pending would suspend the whole page to its skeleton.
          when={repos.isSuccess && repos.data.length}
          fallback={
            <Show when={!repos.isPending} fallback={<Skeleton class="h-10 w-full" />}>
              <p class="text-sm text-muted-foreground">{t("org.repos.empty")}</p>
            </Show>
          }
        >
          <ul>
            <For each={repos.data}>
              {(r) => (
                <RepoRow
                  repo={r}
                  manage={manage()}
                  open={open() === r.id}
                  onToggle={() => setOpen(open() === r.id ? undefined : r.id)}
                />
              )}
            </For>
          </ul>
        </Show>
      </CardContent>
    </Card>
  );
}
