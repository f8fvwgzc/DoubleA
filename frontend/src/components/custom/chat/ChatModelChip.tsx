import { useAgenticStatus } from "~/api/queries/oce";
import { t } from "~/i18n";
import { AUTO_AGENT } from "~/lib/agents/consts";
import { effortLabel, useChatModels } from "~/lib/chat/models";
import { cn } from "~/lib/utils";

/**
 * The model and reasoning effort that answer, read-only (R90): OCE fixes them per Agent, so they are set on the
 * agent in Organization → Agents, not per chat (this changes R82's picker). The agent's model, else "Workspace
 * default" and the workspace's default model. "Automatic", or an agent the status does not list (yet): "Set by
 * the agent". Not a control: a note with an accessible name, and the same text as its tooltip.
 */
export function ChatModelChip(props: { ws: string; agentKey: string; compact?: boolean }) {
  const status = useAgenticStatus(() => props.ws);
  const m = useChatModels(() => props.ws);
  const agent = () =>
    props.agentKey !== AUTO_AGENT && status.isSuccess
      ? status.data.agents.find((a) => a.key === props.agentKey)
      : undefined;
  /** The agent's own model, else the workspace's default (null when none is set either). */
  const model = () => agent()?.model ?? m.defaultModel();
  /** Model and effort in full: the Agent page shows it, the side panel puts it in the name and tooltip. */
  const full = () => {
    const a = agent();
    if (!a) return t("composer.model.byAgent");
    const id = model();
    const name =
      a.model ?? (id ? t("composer.model.workspaceDefaultIs", id) : t("composer.model.workspaceDefault"));
    const effort = a.effort ?? m.find(id)?.default_effort;
    return effort ? `${name} · ${effortLabel(effort)}` : name;
  };
  /** The side panel has room for the model only. */
  const shown = () => (props.compact && agent() ? (model() ?? t("composer.model.workspaceDefault")) : full());
  const about = () => (agent() ? t("composer.model.about", full()) : t("composer.model.aboutAuto"));
  return (
    <span
      role="note"
      aria-label={about()}
      title={about()}
      class="inline-flex h-7 min-w-0 items-center px-2 text-xs text-muted-foreground"
    >
      <span aria-hidden="true" class={cn("truncate", props.compact ? "max-w-24" : "max-w-56")}>
        {shown()}
      </span>
    </span>
  );
}
