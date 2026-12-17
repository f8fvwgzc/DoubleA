import { For } from "solid-js";
import { A } from "@solidjs/router";
import { Kanban, List } from "lucide-solid";
import { isActive, type Issue } from "~/api/types";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

export type IssueFilter = "all" | "active" | "backlog";
export type Layout = "list" | "board";

/** `label` is a getter, so it follows the UI language wherever it is read. */
export const FILTERS: { value: IssueFilter; readonly label: string; test: (i: Issue) => boolean }[] = [
  {
    value: "all",
    get label() {
      return t("issues.filter.all");
    },
    test: () => true,
  },
  {
    value: "active",
    get label() {
      return t("issues.filter.active");
    },
    test: (i) => isActive(i.status),
  },
  {
    value: "backlog",
    get label() {
      return t("issues.filter.backlog");
    },
    test: (i) => i.status === "Backlog",
  },
];

export const applyFilter = (issues: Issue[], f: IssueFilter) =>
  issues.filter(FILTERS.find((x) => x.value === f)!.test);

const tab = (on: boolean) =>
  cn(
    "rounded-md border px-2.5 py-1 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
    on ? "bg-accent font-medium" : "border-transparent text-muted-foreground hover:text-foreground",
  );

/**
 * Linear's view bar: filter tabs on the left, list/board on the right. The tabs are links (R85: a tab is a
 * path, with its own history entry), `hrefOf` gives each one's URL; `end`, so only the open one is current.
 */
export function IssueToolbar(props: {
  filter: IssueFilter;
  hrefOf: (f: IssueFilter) => string;
  layout: Layout;
  onLayout: (l: Layout) => void;
  count: number;
}) {
  return (
    <div class="flex h-11 items-center gap-1 border-b px-4">
      <nav aria-label={t("views.nav")} class="flex items-center gap-1">
        <For each={FILTERS}>
          {(f) => (
            <A href={props.hrefOf(f.value)} end class={tab(props.filter === f.value)}>
              {f.label}
            </A>
          )}
        </For>
      </nav>
      <span
        class="ml-2 text-xs text-muted-foreground tabular-nums"
        title={t("issues.toolbar.count", props.count)}
      >
        {props.count}
      </span>
      <fieldset class="m-0 ml-auto flex gap-1 border-0 p-0">
        <legend class="sr-only">{t("issues.toolbar.layout")}</legend>
        <button
          type="button"
          class={tab(props.layout === "list")}
          aria-pressed={props.layout === "list"}
          aria-label={t("issues.toolbar.list")}
          title={t("issues.toolbar.list")}
          onClick={() => props.onLayout("list")}
        >
          <List class="size-3.5" />
        </button>
        <button
          type="button"
          class={tab(props.layout === "board")}
          aria-pressed={props.layout === "board"}
          aria-label={t("issues.toolbar.board")}
          title={t("issues.toolbar.board")}
          onClick={() => props.onLayout("board")}
        >
          <Kanban class="size-3.5" />
        </button>
      </fieldset>
    </div>
  );
}
