import { useNavigate } from "@solidjs/router";
import { switchRole } from "~/api/mutations/session";
import type { Role, RoleOption } from "~/api/types";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { roleOptionLabel } from "../common/role";

/** Strongest first: the role a workspace entry switches to when the user holds several there. */
const RANK: Record<Role, number> = { workspace_admin: 0, member: 1, guest: 2, platform_admin: 3 };

/** Switch the login role (R12) with toast feedback; used by the account and workspace menus. */
export function useRoleSwitch() {
  const s = useSession();
  const nav = useNavigate();
  const isCurrent = (o: RoleOption) => o.role === s.me()?.role && (o.workspace_id ?? null) === s.wsId();
  const pick = async (o: RoleOption) => {
    if (isCurrent(o)) return;
    const id = toast.loading(t("shell.switchingRole"));
    try {
      await switchRole(o);
      toast.success(t("shell.roleSwitched", roleOptionLabel(o)), { id });
      nav("/", { replace: true });
    } catch (e) {
      toast.error(t("shell.roleSwitchFailed"), { id, description: (e as Error).message });
    }
  };
  /** One entry per workspace: the role in use for the current one, else the strongest role held there. */
  const workspaces = (): RoleOption[] => {
    const by = new Map<string, RoleOption>();
    for (const o of s.me()?.available_roles ?? []) {
      if (!o.workspace_id) continue;
      const prev = by.get(o.workspace_id);
      if (!prev || isCurrent(o) || (!isCurrent(prev) && RANK[o.role] < RANK[prev.role])) {
        by.set(o.workspace_id, o);
      }
    }
    return [...by.values()];
  };
  /** The platform console login, when the user has one. */
  const consoleRole = () => s.me()?.available_roles.find((o) => o.role === "platform_admin");
  /** The active workspace's name, from the login roles. */
  const workspaceName = () =>
    s.me()?.available_roles.find((o) => o.workspace_id && o.workspace_id === s.wsId())?.workspace_name;
  return { isCurrent, pick, workspaces, consoleRole, workspaceName };
}
