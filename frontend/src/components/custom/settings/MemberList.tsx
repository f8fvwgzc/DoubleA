import { For, Match, Show, Switch } from "solid-js";
import { Bot } from "lucide-solid";
import type { Member, Role } from "~/api/types";
import { Avatar } from "~/components/custom/common/Avatar";
import { Badge } from "~/components/ui/badge";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";

const ROLES = new Set<string>(["platform_admin", "workspace_admin", "member", "guest"]);
/** Known roles are translated; anything else shows as sent. */
export const memberRoleLabel = (r: string) => (ROLES.has(r) ? t(`members.roles.${r as Role}`) : r);

function MemberRow(props: { m: Member }) {
  const agent = () => props.m.user.kind === "agent";
  return (
    <li class="flex h-12 items-center gap-3 px-6 text-sm">
      <Show when={agent()} fallback={<Avatar name={props.m.user.name} size="md" />}>
        <Bot class="size-7 shrink-0 rounded-full bg-violet-500/10 p-1.5 text-violet-500" aria-hidden="true" />
      </Show>
      <div class="flex min-w-0 flex-1 flex-col sm:flex-row sm:items-center sm:gap-3">
        <span class="truncate font-medium">{props.m.user.name}</span>
        <span class="truncate text-xs text-muted-foreground sm:text-sm">
          {agent() ? props.m.user.agent_key : props.m.user.email}
        </span>
      </div>
      <span class="ml-auto flex shrink-0 gap-1">
        <Show when={agent()}>
          <Badge variant="secondary">{t("members.agent")}</Badge>
        </Show>
        <Badge variant="outline">{memberRoleLabel(props.m.role)}</Badge>
      </span>
    </li>
  );
}

/** Members as divided rows (inside a "flush" SettingsCard), with loading and failed states. */
export function MemberList(props: { members: Member[]; pending: boolean; failed: boolean }) {
  return (
    <Switch>
      <Match when={props.pending}>
        <div class="flex flex-col gap-3 px-6 py-5" aria-busy="true">
          <Skeleton class="h-6 w-1/2" />
          <Skeleton class="h-6 w-2/3" />
          <Skeleton class="h-6 w-1/3" />
        </div>
      </Match>
      <Match when={props.failed}>
        <p role="alert" class="px-6 py-5 text-sm text-destructive">
          {t("members.loadFailed")}
        </p>
      </Match>
      <Match when={true}>
        <ul class="flex flex-col divide-y">
          <For each={props.members}>{(m) => <MemberRow m={m} />}</For>
        </ul>
      </Match>
    </Switch>
  );
}
