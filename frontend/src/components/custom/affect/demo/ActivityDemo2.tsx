/*
 * Demo of the issue-activity ports, part 2 (/dev/affect → Activity): TagInput and FilterMenu.
 * Rendered by ActivityDemo. Sample data is DoubleA's own.
 */
import { createSignal } from "solid-js";
import { FilterMenu, type FilterGroup, type FilterValue } from "../components/FilterMenu";
import { TagInput } from "../components/TagInput";
import { DemoSection } from "./DemoSection";

const GROUPS: FilterGroup[] = [
  {
    id: "status",
    label: "Status",
    options: [
      { id: "backlog", label: "Backlog", color: "#a1a1aa" },
      { id: "todo", label: "Todo", color: "#71717a" },
      { id: "in-progress", label: "In progress", color: "#f59e0b" },
      { id: "in-review", label: "In review", color: "#0a84ff" },
      { id: "done", label: "Done", color: "#1f9d55" },
    ],
  },
  {
    id: "priority",
    label: "Priority",
    chipPrefix: "Priority: ",
    options: [
      { id: "urgent", label: "Urgent" },
      { id: "high", label: "High" },
      { id: "medium", label: "Medium" },
      { id: "low", label: "Low" },
    ],
  },
  {
    id: "label",
    label: "Label",
    options: [
      { id: "bug", label: "bug", color: "#e5484d" },
      { id: "feature", label: "feature", color: "#a651f0" },
      { id: "frontend", label: "frontend", color: "#0a84ff" },
      { id: "backend", label: "backend", color: "#1f9d55" },
      { id: "design", label: "design", color: "#f59e0b" },
    ],
  },
  {
    id: "assignee",
    label: "Assignee",
    options: [
      { id: "mia", label: "Mia Chen" },
      { id: "jonas", label: "Jonas Berg" },
      { id: "priya", label: "Priya Nair" },
      { id: "alex", label: "Alex Kim" },
    ],
  },
];

const LABEL = /^[a-z0-9][a-z0-9-]*$/;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export function ActivityDemo2() {
  const [labels, setLabels] = createSignal(["bug", "frontend"]);
  const [filters, setFilters] = createSignal<FilterValue>({
    status: ["todo", "in-progress"],
    label: ["bug"],
  });
  const summary = () =>
    Object.entries(filters())
      .filter(([, ids]) => ids.length)
      .map(([group, ids]) => `${group}: ${ids.join(", ")}`)
      .join(" · ") || "No filters – every issue shows.";

  return (
    <>
      <DemoSection title="Tag input" slug="tag-input">
        <div class="grid w-full max-w-[420px] gap-5">
          <TagInput
            label="Labels"
            value={labels()}
            onChange={setLabels}
            max={6}
            placeholder="Add label…"
            normalize={(t) => t.trim().toLowerCase()}
            validate={(t) => LABEL.test(t) || "Use lowercase letters, digits and dashes."}
            hint="Enter, comma or Tab adds a label. Backspace twice takes the last one back."
          />
          <TagInput
            label="Notify"
            optional
            avatar
            splitOnSpace
            name="notify"
            defaultValue={["mia@example.com"]}
            placeholder="Add email…"
            normalize={(t) => t.trim().toLowerCase()}
            validate={(t) => EMAIL.test(t) || "That doesn't look like an email."}
            hint="Paste a list – spaces and commas split it."
          />
          <p class="text-xs text-muted-foreground">Labels on ENG-142: {labels().join(", ") || "none"}</p>
        </div>
      </DemoSection>

      <DemoSection title="Filter menu" slug="filter-menu">
        <div class="flex w-full max-w-[400px] flex-col gap-2">
          <FilterMenu title="Filter issues" groups={GROUPS} value={filters()} onChange={setFilters} />
          <p class="text-xs text-muted-foreground">{summary()}</p>
        </div>
      </DemoSection>
    </>
  );
}
