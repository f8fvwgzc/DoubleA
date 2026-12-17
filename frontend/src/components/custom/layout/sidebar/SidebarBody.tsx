import { Show } from "solid-js";
import { Bot, ChartNoAxesCombined, CircleUser, ClipboardList, Compass, Inbox, Library } from "lucide-solid";
import { t } from "~/i18n";
import { prefs } from "~/stores/prefs";
import { Agentic } from "../../common/Agentic";
import { LiveDot } from "../../common/LiveDot";
import { SidebarLink } from "../SidebarLink";
import { SidebarHeader } from "./SidebarHeader";
import { TeamTree } from "./TeamTree";
import { AGENT_PATH } from "~/lib/chat/paths";

/**
 * Sidebar content, shared by the desktop panel and the mobile drawer (R81): workspace row, personal
 * links (Inbox, My issues, Agent), a gap, workspace areas (Project overview, Requests, Knowledge &
 * Artifacts, Compass), then the teams tree and realtime state. Settings, organization and members live
 * in the workspace menu.
 */
export function SidebarBody(props: { unread: number }) {
  return (
    <div class="flex h-full w-60 flex-col bg-sidebar text-sidebar-foreground">
      <SidebarHeader />
      <nav
        aria-label={t("shell.mainNav")}
        class="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto px-2 pt-1 pb-2"
      >
        <ul class="flex flex-col gap-0.5">
          <li>
            <SidebarLink
              href="/inbox"
              icon={<Inbox />}
              label={t("routes.inbox")}
              count={props.unread}
              countLabel={t("inbox.unread", props.unread)}
            />
          </li>
          <li>
            <SidebarLink href="/my-issues" icon={<CircleUser />} label={t("routes.myIssues")} />
          </li>
          <Agentic>
            <li>
              <SidebarLink href={AGENT_PATH} icon={<Bot />} label={t("shell.agent")} />
            </li>
          </Agentic>
        </ul>
        <ul class="flex flex-col gap-0.5">
          <li>
            <SidebarLink href="/projects" icon={<ChartNoAxesCombined />} label={t("shell.projectOverview")} />
          </li>
          <li>
            <SidebarLink href="/requests" icon={<ClipboardList />} label={t("routes.requests")} />
          </li>
          <li>
            <SidebarLink href="/knowledge" icon={<Library />} label={t("routes.knowledge")} />
          </li>
          <li>
            <SidebarLink href="/compass" icon={<Compass />} label={t("routes.compass")} />
          </li>
        </ul>
        <Show when={prefs.sidebar.teams}>
          <TeamTree />
        </Show>
      </nav>
      <div class="flex h-10 shrink-0 items-center px-4">
        <LiveDot />
      </div>
    </div>
  );
}
