import { useAgents } from "~/api/queries/runs";
import { useSession } from "~/lib/session";

export { AGENTS_SETUP, AUTO_AGENT } from "./consts";

export type UsableAgent = { key: string; name: string };

/**
 * The agents a person can pick to answer or run work. No agent is built in (R89): a workspace may have none,
 * and any key saved earlier may be gone. Active agents with an `agent_key`, in the server's order.
 */
export function useUsableAgents(ws: () => string | null | undefined) {
  const query = useAgents(ws);
  const list = (): UsableAgent[] =>
    query.isSuccess
      ? query.data
          .filter((a) => a.user.is_active && a.user.agent_key)
          .map((a) => ({ key: a.user.agent_key!, name: a.user.name }))
      : [];
  return {
    query,
    list,
    /** Loaded, and there is none to pick: show `NoAgents` in place of the picker and its action. */
    none: () => query.isSuccess && list().length === 0,
    /** `key` if it is still usable, else the first usable agent (undefined while loading or when none). */
    resolve: (key?: string | null) => {
      const l = list();
      return l.find((a) => a.key === key)?.key ?? l[0]?.key;
    },
    name: (key?: string | null) => (key ? list().find((a) => a.key === key)?.name : undefined),
  };
}

/** Whether this person may create agents (R23, R46): agent managers, or owners of a team (the server decides). */
export function useCanCreateAgents() {
  const s = useSession();
  return () => !s.readOnly() && (s.can("agent.manage") || !!s.me()?.teams?.some((m) => m.role === "owner"));
}
