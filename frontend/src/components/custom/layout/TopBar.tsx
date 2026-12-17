import { Show } from "solid-js";
import { useLocation } from "@solidjs/router";
import { MessageSquare } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { Agentic } from "../common/Agentic";
import { Breadcrumbs } from "../common/Breadcrumbs";
import { chatOpen, toggleChat } from "~/lib/chat/open";
import { onAgentPage } from "~/lib/chat/paths";
import { SidebarTrigger } from "./sidebar/SidebarTrigger";
import { UserMenu } from "./UserMenu";

/**
 * Page header (shadcn sidebar-07 style): sidebar trigger | breadcrumbs (same trail as the tab title),
 * then agent chat and the account menu. Theme and language moved to the workspace menu.
 */
export function TopBar() {
  const s = useSession();
  const loc = useLocation();
  // The agent page is the chat itself; the side panel shows nothing there (R82).
  const onAgents = () => onAgentPage(loc.pathname);
  return (
    <header class="flex h-12 shrink-0 items-center gap-2 border-b px-3 md:px-4">
      <SidebarTrigger class="-ml-1" />
      <div aria-hidden="true" class="mr-1 h-4 w-px shrink-0 bg-border" />
      <Breadcrumbs />
      <div class="ml-auto flex shrink-0 items-center gap-1">
        <Agentic>
          <Show when={s.can("agent.use") && !onAgents()}>
            <Button
              size="icon"
              variant="ghost"
              class="size-8 text-muted-foreground hover:text-foreground"
              onClick={toggleChat}
              aria-expanded={chatOpen()}
              aria-controls="chat-panel"
              aria-label={t("shell.chat")}
              title={t("shell.chat")}
            >
              <MessageSquare />
            </Button>
          </Show>
        </Agentic>
        <UserMenu />
      </div>
    </header>
  );
}
