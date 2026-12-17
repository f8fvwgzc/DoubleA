import { For, Show } from "solid-js";
import { useNavigate } from "@solidjs/router";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { ChevronDown, CircleUser, LogOut } from "lucide-solid";
import { logout } from "~/api/mutations/session";
import type { RoleOption } from "~/api/types";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import { toast } from "~/stores/toast";
import { useSession } from "~/lib/session";
import { Avatar } from "../common/Avatar";
import { roleOptionLabel } from "../common/role";
import { useRoleSwitch } from "./role-switch";
import { MenuLabel, MenuRadio } from "./sidebar/menu-parts";

const keyOf = (o: RoleOption) => `${o.role}:${o.workspace_id ?? ""}`;

/** Header account button (avatar + name): who am I, switch login role (R12), my account, sign out. */
export function UserMenu() {
  const s = useSession();
  const nav = useNavigate();
  const r = useRoleSwitch();
  const me = () => s.me();
  const label = () => {
    const name = me()?.user.name;
    return name ? t("shell.accountOf", name) : t("shell.account");
  };
  // "" = controlled with nothing checked (undefined would hand the state to Kobalte).
  const currentKey = () => {
    const o = me()?.available_roles.find((x) => r.isCurrent(x));
    return o ? keyOf(o) : "";
  };
  const pickKey = (k: string) => {
    const o = me()?.available_roles.find((x) => keyOf(x) === k);
    if (o) void r.pick(o);
  };
  const signOut = async () => {
    await logout();
    nav("/", { replace: true });
    toast.info(t("shell.signedOut"));
  };
  return (
    <DropdownMenu gutter={4} placement="bottom-end">
      <DropdownMenuTrigger
        aria-label={label()}
        class="flex h-8 min-w-0 items-center gap-2 rounded-md px-1.5 text-sm outline-none hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 data-[expanded]:bg-accent"
      >
        <Avatar name={me()?.user.name} size="sm" />
        <span class="hidden max-w-40 truncate font-medium sm:inline">{me()?.user.name}</span>
        <ChevronDown aria-hidden="true" class="size-3.5 shrink-0 text-muted-foreground" />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="w-64">
        <div class="px-2 py-1.5">
          <p class="truncate text-sm font-medium">{me()?.user.name}</p>
          <p class="truncate text-xs text-muted-foreground">{me()?.user.email}</p>
        </div>
        <DropdownMenuSeparator />
        {/* A radio group, so screen readers hear which role is in use (menuitemradio + aria-checked). */}
        <DM.RadioGroup value={currentKey()} onChange={pickKey}>
          <MenuLabel>{t("shell.switchRole")}</MenuLabel>
          <For each={me()?.available_roles}>
            {(o) => <MenuRadio value={keyOf(o)} label={roleOptionLabel(o)} closeOnSelect />}
          </For>
        </DM.RadioGroup>
        <DropdownMenuSeparator />
        <Show when={!s.isConsole()}>
          <DropdownMenuItem onSelect={() => nav("/settings")}>
            <CircleUser class="text-muted-foreground" />
            {t("shell.myAccount")}
          </DropdownMenuItem>
        </Show>
        <DropdownMenuItem onSelect={signOut}>
          <LogOut class="text-muted-foreground" />
          {t("shell.signOut")}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
