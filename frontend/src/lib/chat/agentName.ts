import { useAgents } from "~/api/queries/runs";
import { t } from "~/i18n";
import { AUTO_AGENT } from "~/lib/agents/consts";

/**
 * Who a chat talks to, by agent key (R89: no agent is built in): the agent's name (a disabled one's too), the key
 * of an agent that is gone (history), and a neutral "Agent" while the server has not picked one (AUTO_AGENT).
 */
export function useAgentName(ws: () => string | null | undefined) {
  const agents = useAgents(ws);
  return (key: string | null | undefined): string => {
    if (!key || key === AUTO_AGENT) return t("composer.agent.label");
    const a = agents.isSuccess ? agents.data.find((x) => x.user.agent_key === key) : undefined;
    return a?.user.name || key;
  };
}
