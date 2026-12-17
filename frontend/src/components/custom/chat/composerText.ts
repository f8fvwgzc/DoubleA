import { t } from "~/i18n";
import { useUsableAgents } from "~/lib/agents/usable";
import { useWorkspaceName } from "./ScopePicker";

/**
 * The composer's agent facts (R89): the placeholder names the chosen agent ("an agent" while the server
 * picks), and `none` once the workspace is known to have no agent to answer.
 */
export function useComposerAgent(ws: () => string, agentKey: () => string) {
  const agents = useUsableAgents(ws);
  const wsName = useWorkspaceName(ws);
  return {
    none: agents.none,
    placeholder: () => {
      const who = agents.name(agentKey()) ?? t("composer.agent.any");
      const name = wsName();
      return name ? t("composer.placeholder", who, name) : t("composer.placeholderAny", who);
    },
  };
}

/** `said` put in place of the selection, a space before it when needed; `caret` goes right after it. */
export function insertAt(value: string, said: string, start: number, end: number, max: number) {
  const before = value.slice(0, start);
  const lead = before && !/\s$/.test(before) ? " " : "";
  return {
    text: (before + lead + said + value.slice(end)).slice(0, max),
    caret: Math.min(start + lead.length + said.length, max),
  };
}
