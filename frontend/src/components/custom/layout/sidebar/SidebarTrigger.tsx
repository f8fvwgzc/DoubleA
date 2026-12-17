import { PanelLeft } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { modKey } from "~/lib/hotkeys";
import { cn } from "~/lib/utils";
import { SIDEBAR_ID, useSidebar } from "./context";

const mac = () => modKey() === "⌘";

/** Header button that shows or hides the sidebar (the drawer on small screens). Same as Cmd/Ctrl+B. */
export function SidebarTrigger(props: { class?: string }) {
  const sb = useSidebar();
  return (
    <Button
      ref={sb.setTrigger}
      variant="ghost"
      size="icon"
      class={cn("size-7 text-muted-foreground hover:text-foreground", props.class)}
      aria-label={t("shell.toggleSidebar")}
      title={`${t("shell.toggleSidebar")} (${modKey()}B)`}
      aria-keyshortcuts={mac() ? "Meta+B" : "Control+B"}
      aria-expanded={sb.expanded()}
      aria-controls={SIDEBAR_ID}
      onClick={() => sb.toggle()}
    >
      <PanelLeft />
    </Button>
  );
}
