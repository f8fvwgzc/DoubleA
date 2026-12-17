import { For, Show } from "solid-js";
import { useQueryClient } from "@tanstack/solid-query";
import { Bot } from "lucide-solid";
import { useDisableAgent } from "~/api/mutations/runs";
import { oceKeys, type AgentOceStatus } from "~/api/queries/oce";
import { useAgentRules } from "~/api/queries/runs";
import type { Agent } from "~/api/types";
import { Badge } from "~/components/ui/badge";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { useLookup } from "~/lib/lookup";
import { useSession } from "~/lib/session";
import { cn } from "~/lib/utils";
import { confirm } from "~/stores/dialog";
import { OceBadge } from "./OceBadge";

/**
 * One agent: teams, the tools Cedar allows it (R24), its state in OpenClaw Enterprise (R90), Edit (R46) and
 * Disable, shown as `can_edit` / `can_disable` say (computed by work-svc for the caller). Disabling stops new
 * runs, takes it out of OCE and keeps the history.
 */
export function AgentRow(props: { agent: Agent; oce?: AgentOceStatus; onEdit?: (key: string) => void }) {
  const s = useSession();
  const l = useLookup();
  const qc = useQueryClient();
  const disable = useDisableAgent();
  const key = () => props.agent.user.agent_key!;
  const active = () => props.agent.user.is_active;
  // Guests may not use agents (Cedar): their rules query would only answer 403.
  const rules = useAgentRules(s.wsId, key, () => active() && s.can("agent.use"));
  // The server decides per caller (team owners only for agents they created):
  // admins may also edit a disabled agent, and saving it enables it again.
  const mayEdit = () => !s.readOnly() && props.agent.can_edit;
  const mayDisable = () => active() && !s.readOnly() && props.agent.can_disable;
  const askDisable = async () => {
    const yes = await confirm({
      title: t("agents.row.disableTitle", props.agent.user.name),
      description: t("agents.row.disableBody"),
      confirmLabel: t("agents.row.disable"),
      destructive: true,
    });
    if (!yes) return;
    const ws = s.wsId()!;
    // The list replaces this row as soon as it is marked disabled, so the follow-up rides on the promise.
    // The agent leaves OCE, and it may have been the one that designs agents.
    void disable
      .mutateAsync(key())
      .catch(() => undefined) // the mutation reports the error
      .then(() => {
        void qc.invalidateQueries({ queryKey: oceKeys.status(ws) });
        void qc.invalidateQueries({ queryKey: oceKeys.designer(ws) });
      });
  };
  return (
    <div class={cn("flex flex-col gap-2 border-b px-4 py-3 text-sm", !active() && "opacity-60")}>
      <div class="flex flex-wrap items-center gap-2">
        <Bot class="size-4 shrink-0 text-violet-500" />
        <span class="font-medium">{props.agent.user.name}</span>
        <span class="text-muted-foreground">{key()}</span>
        {/* A disabled agent is not in OCE: no OCE badge. */}
        <Show when={active()} fallback={<Badge variant="outline">{t("agents.row.disabled")}</Badge>}>
          <Show when={props.oce}>{(o) => <OceBadge item={o()} />}</Show>
        </Show>
        <span class="ml-auto flex items-center gap-1">
          <For each={props.agent.team_ids}>{(id) => <Badge variant="outline">{l.team(id)?.key}</Badge>}</For>
          <Show when={mayEdit() && props.onEdit}>
            <Button size="sm" variant="ghost" class="h-7" onClick={() => props.onEdit?.(key())}>
              {t("common.edit")}
            </Button>
          </Show>
          <Show when={mayDisable()}>
            <Button size="sm" variant="ghost" class="h-7" disabled={disable.isPending} onClick={askDisable}>
              {t("agents.row.disable")}
            </Button>
          </Show>
        </span>
      </div>
      {/* `data` only after success: a pending read would put the whole page back under Suspense. */}
      <Show when={rules.isSuccess && rules.data}>
        {(r) => (
          <p class="text-xs text-muted-foreground">
            {t(
              "agents.row.rules",
              r().tools_allow.join(", ") || t("agents.row.none"),
              r().tools_deny.join(", ") || t("agents.row.none"),
            )}
          </p>
        )}
      </Show>
    </div>
  );
}
