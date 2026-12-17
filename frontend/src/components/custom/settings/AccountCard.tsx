import { Show } from "solid-js";
import { Avatar } from "~/components/custom/common/Avatar";
import { roleLabel } from "~/components/custom/common/role";
import { Badge } from "~/components/ui/badge";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { SettingsCard } from "./SettingsCard";

/** Who is signed in, in which role and workspace. Theme and language now live in the workspace menu. */
export function AccountCard() {
  const s = useSession();
  const workspace = () =>
    s.me()?.available_roles.find((r) => !!r.workspace_id && r.workspace_id === s.wsId())?.workspace_name;
  return (
    <SettingsCard title={t("settings.account")} description={t("settings.accountDesc")}>
      <Show when={s.me()}>
        {(me) => (
          <div class="flex items-center gap-3">
            <Avatar name={me().user.name} size="md" class="size-9 text-xs" />
            <div class="flex min-w-0 flex-1 flex-col">
              <p class="truncate text-sm font-medium">{me().user.name}</p>
              <p class="truncate text-xs text-muted-foreground">{me().user.email}</p>
            </div>
            <div class="flex shrink-0 flex-col items-end gap-1">
              <Badge variant="outline">{roleLabel(me().role)}</Badge>
              <Show when={workspace()}>
                {(name) => <span class="max-w-40 truncate text-xs text-muted-foreground">{name()}</span>}
              </Show>
            </div>
          </div>
        )}
      </Show>
      <p class="text-xs text-muted-foreground">{t("settings.movedHint")}</p>
    </SettingsCard>
  );
}
