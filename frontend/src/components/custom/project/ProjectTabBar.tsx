import { For, Show } from "solid-js";
import { useLocation } from "@solidjs/router";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { PROJECT_TABS, tabLabel, tabOf } from "./projectTabs";

const TAB =
  "relative flex h-9 shrink-0 items-center gap-1.5 rounded-md px-2.5 text-sm whitespace-nowrap outline-none " +
  "transition-colors focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset " +
  "after:absolute after:inset-x-2 after:bottom-0 after:h-0.5 after:rounded-full";
const ON = "font-medium text-foreground after:bg-foreground";
const OFF = "text-muted-foreground hover:text-foreground after:bg-transparent";

/**
 * Linear-style tab bar under the project header (R85). Each tab is a plain link (the router handles the
 * click) so a sub-route keeps its tab active: `/work/view/9` marks "Work board" with aria-current.
 * The Work board tab shows the number of open issues (not Done, not Canceled).
 */
export function ProjectTabBar(props: { base: string; open: number; counting?: boolean }) {
  const loc = useLocation();
  const active = () => tabOf(loc.pathname);
  return (
    <nav aria-label={t("project.tabs.label")} class="-mx-2.5 flex items-center gap-0.5 overflow-x-auto">
      <For each={PROJECT_TABS}>
        {(tab) => (
          <a
            href={props.base + tab.path}
            aria-current={active() === tab.id ? "page" : undefined}
            class={cn(TAB, active() === tab.id ? ON : OFF)}
          >
            {tabLabel(tab.id)}
            <Show when={tab.id === "work" && !props.counting}>
              <span
                aria-hidden="true"
                class="min-w-5 rounded-full bg-muted px-1.5 text-center text-xs font-medium text-muted-foreground tabular-nums"
              >
                {props.open}
              </span>
              <span class="sr-only">, {t("project.tabs.openCount", props.open)}</span>
            </Show>
          </a>
        )}
      </For>
    </nav>
  );
}
