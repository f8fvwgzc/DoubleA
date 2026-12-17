import { createSignal, For, Show } from "solid-js";
import { useNavigate, useParams } from "@solidjs/router";
import { Plus, Settings2 } from "lucide-solid";
import { useIterationWrites } from "~/api/mutations/iterations";
import { useIterationSettings, useIterations, useTeams } from "~/api/queries/workspace";
import type { Iteration } from "~/api/types";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { CloseIterationDialog } from "~/components/custom/iterations/CloseIterationDialog";
import { IterationRow } from "~/components/custom/iterations/IterationRow";
import { PeriodDialog, type PeriodTarget } from "~/components/custom/iterations/PeriodDialog";
import { openTeamSettings } from "~/components/custom/team/settings/TeamSettingsDialog";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { Select } from "~/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "~/components/ui/tabs";
import { t } from "~/i18n";
import { canManageTeam } from "~/lib/iterations";
import { iterationsUrl, teamUrl } from "~/lib/links";
import { useLookup } from "~/lib/lookup";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";

/**
 * "/team/:key/iterations" (R84): a team's planning periods. Current and planned (with Awaiting closure on
 * top) or Past periods; the team's owner and workspace admins create, edit and close them.
 */
export default function IterationsPage() {
  const params = useParams();
  const navigate = useNavigate();
  const s = useSession();
  const l = useLookup();
  const teams = useTeams(s.wsId);
  const team = () => l.teams().find((x) => x.key === params.key);
  const list = useIterations(() => team()?.id);
  const cadence = useIterationSettings(() => team()?.id);
  const writes = useIterationWrites(() => team()?.id ?? "");
  const [period, setPeriod] = createSignal<PeriodTarget>(null);
  const [closing, setClosing] = createSignal<Iteration | null>(null);
  const manage = () => canManageTeam(s, team());
  const all = () => list.data ?? [];
  const awaiting = () => all().filter((i) => i.state === "awaiting_closure");
  const upcoming = () => all().filter((i) => i.state === "current" || i.state === "planned");
  const past = () =>
    all()
      .filter((i) => i.state === "closed")
      .toReversed();
  const last = () => all().at(-1)?.ends_on;
  const mine = () => l.teams().filter((x) => !!x.my_role || s.me()?.role === "workspace_admin");
  usePageMeta(() => ({
    title: t("iterations.page.title"),
    crumbs: [{ label: team()?.name ?? params.key ?? "", href: teamUrl(params.key ?? "") }],
  }));
  const rows = (items: Iteration[]) => (
    <ul class="rounded-md border">
      <For each={items}>
        {(it) => (
          <IterationRow
            iteration={it}
            canManage={manage()}
            onEdit={() => setPeriod({ mode: "edit", iteration: it })}
            onClose={() => setClosing(it)}
          />
        )}
      </For>
    </ul>
  );

  return (
    <Show
      when={team()}
      fallback={
        <Show
          when={teams.isPending}
          fallback={<EmptyState title={t("iterations.page.notFound")} hint={params.key ?? ""} />}
        >
          <Skeleton class="m-6 h-48" />
        </Show>
      }
    >
      {(tm) => (
        <div class="mx-auto flex w-full max-w-4xl flex-col gap-5 p-4 sm:p-6">
          <header class="flex flex-wrap items-center gap-2">
            <h1 class="mr-auto text-xl font-semibold">{t("iterations.page.title")}</h1>
            <Select
              class="w-44"
              aria-label={t("iterations.page.team")}
              options={mine().map((x) => ({ value: x.key, label: x.name }))}
              value={tm().key}
              onChange={(k) => navigate(iterationsUrl(k))}
            />
            <Show when={manage()}>
              <Button variant="outline" onClick={() => openTeamSettings(tm().id, "iterations")}>
                <Settings2 aria-hidden="true" />
                {t("iterations.page.cadenceButton")}
              </Button>
              <Button onClick={() => setPeriod({ mode: "create", after: last() })}>
                <Plus aria-hidden="true" />
                {t("iterations.page.create")}
              </Button>
            </Show>
          </header>
          <p class="text-sm text-muted-foreground">
            {cadence.data?.auto
              ? t("iterations.page.cadence", cadence.data.weeks ?? 2)
              : t("iterations.page.manual")}
          </p>
          <Show when={!list.isPending} fallback={<Skeleton class="h-48" />}>
            <Show when={awaiting().length}>
              <section class="flex flex-col gap-2" aria-labelledby="awaiting-h">
                <h2 id="awaiting-h" class="text-sm font-medium">
                  {t("iterations.page.awaiting")}
                </h2>
                <p class="text-xs text-muted-foreground">{t("iterations.page.awaitingHint")}</p>
                {rows(awaiting())}
              </section>
            </Show>
            <Tabs defaultValue="upcoming" class="flex flex-col gap-3">
              <TabsList>
                <TabsTrigger value="upcoming">{t("iterations.page.upcoming")}</TabsTrigger>
                <TabsTrigger value="past">{t("iterations.page.past")}</TabsTrigger>
              </TabsList>
              <TabsContent value="upcoming">
                <Show
                  when={upcoming().length}
                  fallback={
                    <EmptyState title={t("iterations.page.empty")} hint={t("iterations.page.emptyHint")} />
                  }
                >
                  {rows(upcoming())}
                </Show>
              </TabsContent>
              <TabsContent value="past">
                <Show when={past().length} fallback={<EmptyState title={t("iterations.page.emptyPast")} />}>
                  {rows(past())}
                </Show>
              </TabsContent>
            </Tabs>
          </Show>
          <PeriodDialog target={period()} writes={writes} onDone={() => setPeriod(null)} />
          <CloseIterationDialog
            iteration={closing()}
            all={all()}
            writes={writes}
            onDone={() => setClosing(null)}
          />
        </div>
      )}
    </Show>
  );
}
