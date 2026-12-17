import { For, Show } from "solid-js";
import { useRepoOverview } from "~/api/queries/org";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";

const KINDS = ["god_node", "bridge", "import_cycle", "surprise", "question", "isolated"] as const;
/** Graph labels context-svc counts as definitions; any other label shows as it comes. */
const DEFS = ["Class", "Interface", "Function", "Method", "Endpoint"] as const;
const defLabel = (k: string, n: number) =>
  (DEFS as readonly string[]).includes(k) ? t(`org.defs.${k as (typeof DEFS)[number]}`, n) : `${n} ${k}`;

/** The graph report: languages, definitions, communities and insights (graphify-style analysis). */
export function RepoOverview(props: { repo: string }) {
  const q = useRepoOverview(() => props.repo);
  return (
    <Show
      when={q.data}
      fallback={
        // work-svc answers 503 while context-svc is down or the repo is not in the graph yet.
        <Show
          when={q.isError}
          fallback={
            <div class="flex flex-col gap-2 rounded-md bg-muted/40 p-3" aria-busy="true">
              <span class="sr-only">{t("org.report.loading")}</span>
              <Skeleton class="h-4 w-1/2" />
              <Skeleton class="h-3 w-3/4" />
              <Skeleton class="h-3 w-2/3" />
            </div>
          }
        >
          <div role="alert" class="flex items-center gap-3 rounded-md bg-muted/40 p-3 text-xs">
            <span class="flex-1">{t("org.report.failed")}</span>
            <Button size="sm" variant="outline" disabled={q.isFetching} onClick={() => void q.refetch()}>
              {t("common.retry")}
            </Button>
          </div>
        </Show>
      }
    >
      {(o) => (
        <div class="flex flex-col gap-3 rounded-md bg-muted/40 p-3 text-xs">
          <div class="flex flex-wrap gap-1.5">
            <For each={o().languages}>
              {(l) => (
                <Badge variant="outline">
                  {l.language} · {t("org.report.files", l.files)}
                </Badge>
              )}
            </For>
            <For each={Object.entries(o().definitions ?? {})}>
              {([k, n]) => <Badge variant="secondary">{defLabel(k, n)}</Badge>}
            </For>
          </div>
          <section>
            <h4 class="mb-1 font-medium">{t("org.report.communities")}</h4>
            <ul class="grid grid-cols-2 gap-x-4 gap-y-0.5">
              <For each={o().communities?.slice(0, 10)}>
                {(c) => (
                  <li class="flex justify-between gap-2">
                    <span class="truncate">{c.name}</span>
                    <span class="text-muted-foreground">{t("org.report.community", c.size, c.files)}</span>
                  </li>
                )}
              </For>
            </ul>
          </section>
          <For each={KINDS.filter((k) => o().insights?.[k]?.length)}>
            {(k) => (
              <section>
                <h4 class="mb-1 font-medium">{t(`org.report.${k}`)}</h4>
                <ul class="flex flex-col gap-0.5">
                  <For each={o().insights![k].slice(0, 5)}>
                    {(i) => (
                      <li>
                        <span>{i.title.replaceAll("`", "")}</span>
                        <span class="text-muted-foreground"> — {i.why}</span>
                      </li>
                    )}
                  </For>
                </ul>
              </section>
            )}
          </For>
        </div>
      )}
    </Show>
  );
}
