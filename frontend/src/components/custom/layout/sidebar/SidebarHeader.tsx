import { Show } from "solid-js";
import { A } from "@solidjs/router";
import { Search, SquarePen } from "lucide-solid";
import { Button, buttonVariants } from "~/components/ui/button";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { openNewIssue } from "../../issue/NewIssueDialog";
import { WorkspaceMenu } from "./WorkspaceMenu";

const ICON_BTN = "size-7 text-muted-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground";

/**
 * Top row of the sidebar: workspace switcher, then search and new issue (with their hotkeys).
 * Desktop: pushed down as far as the inset page card, so it lines up with the page header.
 */
export function SidebarHeader() {
  const s = useSession();
  return (
    <div class="flex h-12 shrink-0 items-center gap-1 px-2 md:mt-2">
      <WorkspaceMenu />
      <A
        href="/search"
        class={cn(buttonVariants({ variant: "ghost", size: "icon" }), ICON_BTN)}
        aria-label={t("routes.search")}
        title={`${t("routes.search")} (/)`}
        aria-keyshortcuts="/"
      >
        <Search />
      </A>
      <Show when={!s.readOnly()}>
        <Button
          variant="ghost"
          size="icon"
          class={ICON_BTN}
          aria-label={t("shell.newIssue")}
          title={`${t("shell.newIssue")} (C)`}
          aria-keyshortcuts="C"
          onClick={() => openNewIssue()}
        >
          <SquarePen />
        </Button>
      </Show>
    </div>
  );
}
