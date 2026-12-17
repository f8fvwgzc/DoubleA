import { createSignal, For, Index, onMount, Show } from "solid-js";
import { useSearchParams } from "@solidjs/router";
import { CircleAlert, Search } from "lucide-solid";
import { reason } from "~/api/mutations/feedback";
import { useSearch } from "~/api/queries/search";
import { EmptyState } from "~/components/custom/common/EmptyState";
import { SearchResult } from "~/components/custom/search/SearchResult";
import { Input } from "~/components/ui/input";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { usePageMeta } from "~/lib/page-meta";
import { useSession } from "~/lib/session";

/** "/search?q=" — one box over issues, tasks, comments, projects, code and knowledge (R28/R30). */
export default function SearchPage() {
  usePageMeta(() => ({ title: t("routes.search"), crumbs: [] }));
  const s = useSession();
  const [params, setParams] = useSearchParams<{ q?: string }>();
  const [text, setText] = createSignal(params.q ?? "");
  let timer: ReturnType<typeof setTimeout> | undefined;
  const onInput = (v: string) => {
    setText(v);
    clearTimeout(timer);
    timer = setTimeout(() => setParams({ q: v || undefined }, { replace: true }), 250);
  };
  const q = () => params.q ?? "";
  const res = useSearch(s.wsId, q);
  const hits = () => res.data?.items ?? [];
  // Focus by hand: `autofocus` works once per document, and never after a click focused the nav link.
  let box: HTMLInputElement | undefined;
  onMount(() => box?.focus());
  return (
    <div class="mx-auto flex w-full max-w-3xl flex-col gap-4 p-8">
      <Input
        ref={(el) => (box = el)}
        type="search"
        aria-label={t("routes.search")}
        placeholder={t("search.placeholder")}
        value={text()}
        onInput={(e) => onInput(e.currentTarget.value)}
      />
      <Show
        when={q().length > 1}
        fallback={
          <EmptyState icon={<Search />} title={t("search.startTitle")} hint={t("search.startHint")} />
        }
      >
        <Show
          when={!res.isError}
          fallback={<EmptyState icon={<CircleAlert />} title={t("search.failed")} hint={reason(res.error)} />}
        >
          <Show
            when={hits().length}
            fallback={
              <Show
                when={!res.isFetching}
                fallback={
                  <div class="flex flex-col gap-3 px-3 py-2" aria-busy="true">
                    <span class="sr-only">{t("search.searching")}</span>
                    <Index each={Array(4)}>{() => <Skeleton class="h-9 w-full" />}</Index>
                  </div>
                }
              >
                <EmptyState
                  icon={<Search />}
                  title={t("search.noResults", q())}
                  hint={t("search.noResultsHint")}
                />
              </Show>
            }
          >
            <ul class="flex flex-col" aria-busy={res.isFetching}>
              <For each={hits()}>{(h) => <SearchResult hit={h} />}</For>
            </ul>
          </Show>
        </Show>
      </Show>
    </div>
  );
}
