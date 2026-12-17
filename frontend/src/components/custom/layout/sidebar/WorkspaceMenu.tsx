import { For, Show } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { ChevronsUpDown, CircleUser, Settings, ShieldCheck, Users } from "lucide-solid";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
} from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { useRoleSwitch } from "../role-switch";
import { MenuLabel } from "./menu-parts";
import { PrefsMenuGroups } from "./PrefsMenuGroups";
import { WorkspaceTile } from "./WorkspaceTile";

/**
 * Sidebar header switcher: the active workspace's tile + name. Opens workspaces (switch login role),
 * organization links, and the personal preferences (account, language, appearance).
 */
export function WorkspaceMenu() {
  const s = useSession();
  const nav = useNavigate();
  const r = useRoleSwitch();
  const isActive = (wsId?: string | null) => !!wsId && wsId === s.wsId();
  const name = () => r.workspaceName() ?? "DoubleA";
  return (
    <DropdownMenu gutter={4} placement="bottom-start">
      <DM.Trigger
        aria-label={t("shell.workspaceMenuOf", name())}
        class="flex h-8 min-w-0 flex-1 items-center gap-2 rounded-md px-1.5 text-left text-sidebar-foreground outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-ring data-[expanded]:bg-sidebar-accent"
      >
        <WorkspaceTile name={r.workspaceName()} />
        <span class="flex-1 truncate text-sm font-semibold">{name()}</span>
        <ChevronsUpDown aria-hidden="true" class="size-4 shrink-0 text-muted-foreground" />
      </DM.Trigger>
      <DropdownMenuContent class="max-h-(--kb-popper-content-available-height) w-64 overflow-y-auto">
        <DM.Group>
          <MenuLabel>{t("shell.workspace")}</MenuLabel>
          <For each={r.workspaces()}>
            {(o) => (
              <DropdownMenuItem onSelect={() => r.pick(o)}>
                <WorkspaceTile name={o.workspace_name} class="size-4 rounded-sm text-[9px]" />
                <span class="flex-1 truncate">{o.workspace_name}</span>
                <Show when={isActive(o.workspace_id)}>
                  <span class="rounded-sm bg-muted px-1.5 py-px text-[11px] text-muted-foreground">
                    {t("shell.active")}
                  </span>
                </Show>
              </DropdownMenuItem>
            )}
          </For>
          <Show when={r.consoleRole()}>
            {(o) => (
              <DropdownMenuItem onSelect={() => r.pick(o())}>
                <ShieldCheck class="text-muted-foreground" />
                <span class="flex-1 truncate">{t("routes.console")}</span>
              </DropdownMenuItem>
            )}
          </Show>
        </DM.Group>
        <DropdownMenuSeparator />
        {/* Admins (integrations) and agent users (agents, proposals, skills: R82) both work on /organization. */}
        <Show when={s.can("settings.manage") || (s.agentic() && s.can("agent.use"))}>
          <DropdownMenuItem onSelect={() => nav("/organization")}>
            <Settings class="text-muted-foreground" />
            {t("shell.orgSettings")}
          </DropdownMenuItem>
        </Show>
        <DropdownMenuItem onSelect={() => nav("/members")}>
          <Users class="text-muted-foreground" />
          {t("routes.members")}
        </DropdownMenuItem>
        <DropdownMenuSeparator />
        <DM.Group>
          <MenuLabel>{t("shell.preferences")}</MenuLabel>
          <DropdownMenuItem onSelect={() => nav("/settings")}>
            <CircleUser class="text-muted-foreground" />
            {t("shell.accountAndNotifications")}
          </DropdownMenuItem>
        </DM.Group>
        <PrefsMenuGroups />
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
