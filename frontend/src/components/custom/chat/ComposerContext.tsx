import { Show } from "solid-js";
import { NoAgents } from "~/components/custom/agents/NoAgents";
import type { ChatSettings } from "~/lib/chat/types";
import { AgentPicker } from "./AgentPicker";
import { ScopePicker } from "./ScopePicker";
import { SkillsPicker } from "./SkillsPicker";

/**
 * The light row under the composer card: scope breadcrumb, skills and the agent that answers (NoAgents when the
 * workspace has none, R89).
 */
export function ComposerContext(props: {
  ws: string;
  settings: ChatSettings;
  onSettings: (patch: Partial<ChatSettings>) => void;
  disabled?: boolean;
  noAgents?: boolean;
  /** The chat is saved on the server (its agent is stored there). */
  saved?: boolean;
}) {
  return (
    <div class="flex min-w-0 flex-wrap items-center gap-1.5 px-1">
      <ScopePicker
        ws={props.ws}
        value={props.settings.scope}
        onChange={(scope) => props.onSettings({ scope })}
        disabled={props.disabled}
      />
      <SkillsPicker
        ws={props.ws}
        value={props.settings.skills}
        onChange={(skills) => props.onSettings({ skills })}
        disabled={props.disabled}
      />
      <div class="ml-auto">
        <Show when={!props.noAgents} fallback={<NoAgents compact class="flex-wrap justify-end" />}>
          <AgentPicker
            ws={props.ws}
            value={props.settings.agent_key}
            onChange={(agent_key) => props.onSettings({ agent_key })}
            disabled={props.disabled}
            saved={props.saved}
          />
        </Show>
      </div>
    </div>
  );
}
