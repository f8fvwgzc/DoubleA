import type { Role, RoleOption } from "~/api/types";
import { t } from "~/i18n";

const KEY = {
  platform_admin: "common.roles.platformAdmin",
  workspace_admin: "common.roles.workspaceAdmin",
  member: "common.roles.member",
  guest: "common.roles.guest",
} as const satisfies Record<Role, string>;

/** "Workspace admin" / "ワークスペース管理者". Reactive when read in JSX. */
export const roleLabel = (role: Role): string => t(KEY[role]);

/** A login role with its workspace: "Workspace admin · Acme". */
export const roleOptionLabel = (o: RoleOption): string =>
  o.workspace_name ? `${roleLabel(o.role)} · ${o.workspace_name}` : roleLabel(o.role);
