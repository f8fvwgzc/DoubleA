/*
 * Demo of the ported affectUI navigation components (/dev/affect). Sample data is DoubleA's own.
 */
import { createSignal } from "solid-js";
import { Building, Calendar, FolderKanban, Kanban, List, Users } from "lucide-solid";
import { toast } from "~/components/ui/sonner";
import { Breadcrumb, type BreadcrumbItem } from "../components/Breadcrumb";
import { Pagination } from "../components/Pagination";
import { SegmentedControl } from "../components/SegmentedControl";
import { DemoSection } from "./DemoSection";
import { NavDemo2 } from "./NavDemo2";

const go = (label: string) => () => toast(`Go to ${label}`);
const crumb = (label: string, icon?: BreadcrumbItem["icon"]): BreadcrumbItem => ({
  label,
  icon,
  onClick: go(label),
});

const TOTAL = 1284;

export function NavDemo() {
  const [view, setView] = createSignal("board");
  const [tab, setTab] = createSignal("activity");
  const [page, setPage] = createSignal(3);
  const [pageSize, setPageSize] = createSignal(20);
  const [small, setSmall] = createSignal(1);

  return (
    <div class="flex flex-col">
      <DemoSection title="Segmented control" slug="segmented-control">
        <div class="flex w-full flex-col items-start gap-5">
          <SegmentedControl
            aria-label="Issue view"
            value={view()}
            onChange={setView}
            options={[
              { value: "list", label: "List", icon: <List /> },
              { value: "board", label: "Board", icon: <Kanban /> },
              { value: "calendar", label: "Calendar", icon: <Calendar /> },
            ]}
          />
          <SegmentedControl
            variant="tray"
            aria-label="Issue status"
            defaultValue="active"
            options={[
              { value: "active", label: "Active", count: 24 },
              { value: "backlog", label: "Backlog", count: TOTAL },
              { value: "done", label: "Done" },
              { value: "cancelled", label: "Cancelled", disabled: true },
            ]}
          />
          <div class="w-full max-w-md">
            <SegmentedControl
              kind="tabs"
              variant="underline"
              aria-label="Issue panels"
              value={tab()}
              onChange={setTab}
              options={[
                { value: "activity", label: "Activity", controls: "nav-demo-panel" },
                { value: "comments", label: "Comments", count: 8, controls: "nav-demo-panel" },
                { value: "related", label: "Related", badge: "New", controls: "nav-demo-panel" },
              ]}
            />
            <p id="nav-demo-panel" role="tabpanel" class="pt-3 text-xs text-muted-foreground">
              Showing the {tab()} panel of ENG-142.
            </p>
          </div>
          <div class="w-full max-w-xs">
            <SegmentedControl
              size="sm"
              variant="tray"
              fullWidth
              aria-label="Group by"
              options={[
                { value: "team", label: "Team", icon: <Users /> },
                { value: "project", label: "Project", icon: <FolderKanban /> },
                { value: "none", label: "None" },
              ]}
            />
          </div>
          <SegmentedControl
            size="lg"
            disabled
            aria-label="Layout (disabled)"
            options={[
              { value: "list", ariaLabel: "List", icon: <List /> },
              { value: "board", ariaLabel: "Board", icon: <Kanban /> },
            ]}
          />
        </div>
      </DemoSection>

      <DemoSection title="Breadcrumb" slug="breadcrumb">
        <div class="flex w-full flex-col gap-4">
          <Breadcrumb
            separator="chevron"
            items={[
              crumb("Engineering", <Building />),
              crumb("Platform", <FolderKanban />),
              { label: "ENG-142 Fix login redirect loop" },
            ]}
          />
          <Breadcrumb
            maxItems={3}
            items={[
              crumb("Engineering"),
              crumb("Platform"),
              crumb("Auth"),
              crumb("Sessions"),
              { label: "ENG-157 Refresh tokens expire after an hour instead of a week" },
            ]}
          />
          <div class="w-64 rounded-md border border-dashed border-black/10 p-2 dark:border-white/10">
            <Breadcrumb
              items={[
                crumb("Engineering"),
                crumb("Platform roadmap"),
                crumb("Q4 reliability"),
                { label: "ENG-151 Cache issue list in IndexedDB" },
              ]}
            />
          </div>
        </div>
      </DemoSection>

      <DemoSection title="Pagination" slug="pagination">
        <div class="flex w-full flex-col gap-6">
          <Pagination
            page={page()}
            onPageChange={setPage}
            total={TOTAL}
            pageSize={pageSize()}
            pageSizes={[10, 20, 50]}
            onPageSizeChange={setPageSize}
          />
          <Pagination page={small()} onPageChange={setSmall} pageCount={9} siblings={0} />
          <div class="w-72">
            <Pagination page={page()} onPageChange={setPage} total={TOTAL} pageSize={pageSize()} compact />
          </div>
          <Pagination page={2} onPageChange={() => {}} total={64} disabled />
        </div>
      </DemoSection>

      <NavDemo2 />
    </div>
  );
}
