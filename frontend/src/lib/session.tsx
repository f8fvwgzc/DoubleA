import { createContext, useContext, type Accessor, type ParentProps } from "solid-js";
import { useConfig, useMe } from "~/api/queries/session";
import type { Me } from "~/api/types";

type Session = {
  me: Accessor<Me | undefined>;
  /** Active workspace (from the token). null for the platform console. */
  wsId: Accessor<string | null>;
  isConsole: Accessor<boolean>;
  /** NON_AGENTIC=FALSE -> true. Every agentic button, route and the chat sidebar checks this. */
  agentic: Accessor<boolean>;
  /** Cedar-allowed workspace/platform actions, e.g. can("team.create"). */
  can: (action: string) => boolean;
  /** UI hint only (guests): menus render read-only. Cedar on the server is the real check. */
  readOnly: Accessor<boolean>;
  teamRole: (teamId: string) => "owner" | "member" | undefined;
  leads: (projectId: string) => boolean;
};

const Ctx = createContext<Session>();

export function SessionProvider(props: ParentProps) {
  const me = useMe();
  const config = useConfig();
  const value: Session = {
    me: () => me.data,
    wsId: () => me.data?.workspace_id ?? null,
    isConsole: () => me.data?.role === "platform_admin",
    agentic: () => config.data?.non_agentic === false,
    can: (a) => !!me.data?.permissions.includes(a),
    readOnly: () => me.data?.role === "guest",
    teamRole: (id) => me.data?.teams?.find((t) => t.team_id === id)?.role,
    leads: (id) => !!me.data?.projects?.some((p) => p.project_id === id && p.role === "lead"),
  };
  return <Ctx.Provider value={value}>{props.children}</Ctx.Provider>;
}

export function useSession(): Session {
  const s = useContext(Ctx);
  if (!s) throw new Error("SessionProvider missing");
  return s;
}
