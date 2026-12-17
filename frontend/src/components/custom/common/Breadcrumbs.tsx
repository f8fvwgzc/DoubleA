import { For, Show } from "solid-js";
import { A } from "@solidjs/router";
import { t } from "~/i18n";
import { useCrumbs } from "~/lib/page-meta";

/**
 * Header breadcrumbs from usePageMeta() (the same trail goes into the browser tab title), shadcn look:
 * muted parent links, "/" separators, the current page last. Small screens show only the current page.
 */
export function Breadcrumbs() {
  const meta = useCrumbs();
  return (
    <nav aria-label={t("common.breadcrumb")} class="min-w-0">
      <ol class="flex min-w-0 items-center gap-1.5 text-sm text-muted-foreground">
        <For each={meta().crumbs}>
          {(c) => (
            <>
              <li class="hidden min-w-0 md:flex">
                <Show when={c.href} fallback={<span class="max-w-48 truncate">{c.label}</span>}>
                  {(href) => (
                    <A
                      href={href()}
                      class="max-w-48 truncate rounded-sm transition-colors outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      {c.label}
                    </A>
                  )}
                </Show>
              </li>
              <li role="presentation" aria-hidden="true" class="hidden text-muted-foreground/60 md:block">
                /
              </li>
            </>
          )}
        </For>
        <li class="flex min-w-0">
          <span aria-current="page" class="truncate font-medium text-foreground">
            {meta().title}
          </span>
        </li>
      </ol>
    </nav>
  );
}
