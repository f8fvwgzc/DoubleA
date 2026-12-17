import { createContext, createMemo, useContext, type ParentProps } from "solid-js";
import { useMembers, useProjects, useTeams } from "~/api/queries/workspace";
import type { Member, Project, Team, UserOut } from "~/api/types";
import { useSession } from "./session";

type User = UserOut;
type Lookup = {
  members: () => Member[];
  teams: () => Team[];
  projects: () => Project[];
  user: (id?: string | null) => User | undefined;
  team: (id?: string | null) => Team | undefined;
  project: (id?: string | null) => Project | undefined;
  /** By public id (R79): the 12-hex `slug_id` at the end of `/project/...`. */
  projectBySlug: (slugId?: string | null) => Project | undefined;
};

const Ctx = createContext<Lookup>();

/** Id -> row maps for the active workspace (people and agents, teams, projects). Built once. */
export function LookupProvider(props: ParentProps) {
  const s = useSession();
  const members = useMembers(s.wsId);
  const teams = useTeams(s.wsId);
  const projects = useProjects(s.wsId);
  const users = createMemo(() => new Map((members.data ?? []).map((m) => [m.user.id, m.user])));
  const teamMap = createMemo(() => new Map((teams.data ?? []).map((t) => [t.id, t])));
  const projectMap = createMemo(() => new Map((projects.data ?? []).map((p) => [p.id, p])));
  const slugMap = createMemo(() => new Map((projects.data ?? []).map((p) => [p.slug_id, p])));
  const value: Lookup = {
    members: () => members.data ?? [],
    teams: () => teams.data ?? [],
    projects: () => projects.data ?? [],
    user: (id) => (id ? users().get(id) : undefined),
    team: (id) => (id ? teamMap().get(id) : undefined),
    project: (id) => (id ? projectMap().get(id) : undefined),
    projectBySlug: (slugId) => (slugId ? slugMap().get(slugId) : undefined),
  };
  return <Ctx.Provider value={value}>{props.children}</Ctx.Provider>;
}

export function useLookup(): Lookup {
  const l = useContext(Ctx);
  if (!l) throw new Error("LookupProvider missing");
  return l;
}
