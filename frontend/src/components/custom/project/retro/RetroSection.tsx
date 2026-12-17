import { createUniqueId, Show, type ParentProps } from "solid-js";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";

/**
 * A retrospective section: heading with its count and hint, then its rows (a `<ul>` of RetroRow, or
 * sub-groups). Empty sections say so instead of disappearing, so the page shape stays the same.
 */
export function RetroSection(props: ParentProps<{ title: string; count: number; hint?: string }>) {
  const id = createUniqueId();
  return (
    <section aria-labelledby={id} class="flex flex-col">
      <header class="flex items-baseline gap-2 border-y bg-muted/40 px-4 py-2">
        <h2 id={id} class="text-sm font-medium">
          {props.title}
        </h2>
        <span class="text-xs text-muted-foreground tabular-nums">{fmtNumber(props.count)}</span>
        <Show when={props.hint}>
          <span class="truncate text-xs text-muted-foreground">· {props.hint}</span>
        </Show>
      </header>
      <Show
        when={props.count > 0}
        fallback={<p class="px-4 py-3 text-sm text-muted-foreground">{t("insights.retro.none")}</p>}
      >
        {props.children}
      </Show>
    </section>
  );
}

/** A sub-group inside a section (completed issues of one week). */
export function RetroGroup(props: ParentProps<{ title: string; count: number }>) {
  return (
    <div>
      <h3 class="flex items-baseline gap-2 px-4 pt-3 pb-1 text-xs font-medium text-muted-foreground">
        {props.title}
        <span class="font-normal tabular-nums">{fmtNumber(props.count)}</span>
      </h3>
      <ul>{props.children}</ul>
    </div>
  );
}
