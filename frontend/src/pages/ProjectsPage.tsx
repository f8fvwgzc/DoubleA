import { For, Match, Show, Switch } from "solid-js";
import { A } from "@solidjs/router";
import { FolderKanban } from "lucide-solid";
import { useProjects } from "~/api/queries/workspace";
import { projectStatusLabel } from "~/api/types";
import { Avatar } from "~/components/custom/common/Avatar";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { Progress, Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { projectUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";

const GRID = "grid grid-cols-[1fr_8rem_7rem_8rem_2rem] items-center gap-4 border-b px-4";

/** "/projects" — every project in the workspace with team, lead, status and progress. */
export default function ProjectsPage() {
  const s = useSession();
  const l = useLookup();
  const projects = useProjects(s.wsId); // same cache entry as the lookup; only read for its loading state
  usePageMeta(() => ({ title: t("routes.projects"), crumbs: [] }));
  return (
    <Switch>
      <Match when={projects.isPending && l.projects().length === 0}>
        <div aria-busy="true" class="flex flex-col">
          <span class="sr-only">{t("routes.loading")}</span>
          <For each={[0, 1, 2, 3, 4]}>
            {() => (
              <div class={`${GRID} h-11`}>
                <Skeleton class="h-3.5 w-1/2" />
                <Skeleton class="h-3 w-20" />
                <Skeleton class="h-3 w-16" />
                <Skeleton class="h-1.5 w-full" />
                <Skeleton class="size-5 rounded-full" />
              </div>
            )}
          </For>
        </div>
      </Match>
      <Match when={l.projects().length === 0}>
        <EmptyState
          icon={<FolderKanban />}
          title={t("issues.projects.empty")}
          hint={t("issues.projects.emptyHint")}
        />
      </Match>
      <Match when={true}>
        <div class="flex flex-col">
          <div class={`${GRID} h-9 text-xs text-muted-foreground`}>
            <span>{t("issues.projects.name")}</span>
            <span>{t("issues.projects.team")}</span>
            <span>{t("issues.projects.status")}</span>
            <span>{t("issues.projects.progress")}</span>
            <span class="whitespace-nowrap">{t("issues.projects.lead")}</span>
          </div>
          <For each={l.projects()}>
            {(p) => (
              <A href={projectUrl(p)} class={`${GRID} h-11 text-sm hover:bg-accent/50`}>
                <span class="flex min-w-0 items-center gap-2">
                  <span class="size-2.5 shrink-0 rounded-sm" style={{ background: p.color }} />
                  <span class="truncate font-medium">{p.name}</span>
                </span>
                <span class="truncate text-muted-foreground">{l.team(p.team_id)?.name}</span>
                <span class="truncate text-muted-foreground">{projectStatusLabel(p.status)}</span>
                <span class="flex items-center gap-2">
                  <Progress value={p.progress} class="h-1.5" />
                  <span class="w-9 text-right text-xs text-muted-foreground tabular-nums">
                    {fmtNumber(p.progress, { style: "percent" })}
                  </span>
                </span>
                <Show when={l.user(p.lead_id)} fallback={<span />}>
                  {(u) => <Avatar name={u().name} size="xs" />}
                </Show>
              </A>
            )}
          </For>
        </div>
      </Match>
    </Switch>
  );
}
