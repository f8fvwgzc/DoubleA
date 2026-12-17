import { createEffect, For, Show, untrack } from "solid-js";
import { DropdownMenu as DM } from "@kobalte/core/dropdown-menu";
import { Bot, ChevronDown, Sparkles } from "lucide-solid";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "~/components/ui/dropdown-menu";
import { MenuLabel, MenuRadio } from "~/components/custom/layout/sidebar/menu-parts";
import { t } from "~/i18n";
import { AUTO_AGENT, useUsableAgents } from "~/lib/agents/usable";
import { cn } from "~/lib/utils";
import { barTrigger } from "./ApprovalToggle";
import { MenuLoadFailed, MenuNote } from "./PickerParts";

/** The radio value of "Automatic" (AUTO_AGENT is empty); no agent key has a colon. */
const AUTO_ITEM = "auto:";

/**
 * Which agent answers: "Automatic" (the server picks, R89), then the active agents of the workspace (the ones
 * with an agent_key). A `saved` chat keeps the agent the server stored for it, so it offers no "Automatic"
 * (the server would keep the old agent) and a gone agent gives way to the first usable one, saved with a PATCH.
 */
export function AgentPicker(props: {
  ws: string;
  value: string;
  onChange: (agentKey: string) => void;
  /** Smaller, for the side panel's bar. */
  compact?: boolean;
  disabled?: boolean;
  /** A chat the server has: its agent is stored there. */
  saved?: boolean;
}) {
  const agents = useUsableAgents(() => props.ws);
  const name = () =>
    props.value === AUTO_AGENT ? t("composer.agent.auto") : (agents.name(props.value) ?? props.value);
  // The chosen agent was deleted or disabled (or never existed here). A new chat lets the server pick; a saved
  // one takes the first usable agent. AUTO on a saved chat is the moment before `started` names the server's pick.
  createEffect(() => {
    if (!agents.query.isSuccess || props.value === AUTO_AGENT) return;
    if (agents.list().some((a) => a.key === props.value)) return;
    const next = props.saved ? agents.resolve() : AUTO_AGENT;
    if (next !== undefined) untrack(() => props.onChange(next));
  });
  const offerAuto = () => !props.saved || props.value === AUTO_AGENT;
  return (
    <DropdownMenu placement={props.compact ? "top-start" : "bottom-start"} gutter={6}>
      <DropdownMenuTrigger
        disabled={props.disabled}
        aria-label={t("composer.agent.pick", name())}
        title={t("composer.agent.pick", name())}
        class={barTrigger}
      >
        <Show when={props.value === AUTO_AGENT} fallback={<Bot class="text-violet-500" />}>
          <Sparkles class="text-violet-500" />
        </Show>
        <span class={cn("truncate", props.compact ? "max-w-24" : "max-w-40")}>{name()}</span>
        <ChevronDown />
      </DropdownMenuTrigger>
      <DropdownMenuContent class="max-h-80 w-56 overflow-y-auto">
        <DM.RadioGroup
          value={props.value === AUTO_AGENT ? AUTO_ITEM : props.value}
          onChange={(k) => props.onChange(k === AUTO_ITEM ? AUTO_AGENT : k)}
        >
          <MenuLabel>{t("composer.agent.label")}</MenuLabel>
          <Show when={offerAuto()}>
            <MenuRadio value={AUTO_ITEM} label={t("composer.agent.auto")} icon={<Sparkles />} closeOnSelect />
          </Show>
          <For each={agents.list()}>
            {(a) => <MenuRadio value={a.key} label={a.name} icon={<Bot />} closeOnSelect />}
          </For>
        </DM.RadioGroup>
        <Show when={agents.none()}>
          <MenuNote>{t("composer.agent.none")}</MenuNote>
        </Show>
        <Show when={agents.query.isPending}>
          <MenuNote>{t("common.loading")}</MenuNote>
        </Show>
        <Show when={agents.query.isError}>
          <MenuLoadFailed
            text={t("agents.org.loadFailed")}
            busy={agents.query.isFetching}
            onRetry={() => void agents.query.refetch()}
          />
        </Show>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
