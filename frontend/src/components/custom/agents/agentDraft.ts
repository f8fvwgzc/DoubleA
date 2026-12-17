import type { AgentDetailOut } from "~/api/gen/types.gen";
import type { RawDict } from "~/i18n/en";
import { fromLines, toLines } from "./AgentFormParts";

type Profile = Record<string, unknown>;

/** What the form starts from: an existing agent (key set) or a blank one. */
export type AgentDraft = {
  key?: string;
  name?: string;
  description?: string;
  harness_key?: string;
  skills?: string[];
  team_ids?: string[];
  profile?: Profile | null;
  /** R90: the agent's model and effort in OCE (null = workspace default) and the designer flag. */
  model?: string | null;
  effort?: string | null;
  can_propose_agents?: boolean | null;
};

/** Harness choices. `label` is a key of `agentForm.harness`: the form resolves it with t() at render. */
export const HARNESS: { value: string; label: keyof RawDict["agentForm"]["harness"] }[] = [
  { value: "chat-safe", label: "chat" },
  { value: "plan-safe", label: "plan" },
  { value: "code-sandboxed", label: "code" },
];
export const KEY_RE = /^[a-z][a-z0-9-]{1,79}$/;

/** Profile keys the form edits. Any other key (examples, …) is carried through as it is. */
const EDITED = ["role", "goals", "do", "dont", "output_format"];
const filled = (x: unknown) => x != null && x !== "" && !(Array.isArray(x) && !x.length);

/** A stored or suggested profile as form fields (lists one item per line), plus the keys the form keeps. */
export const profileFields = (p: Profile | null | undefined) => ({
  role: String(p?.role ?? ""),
  goals: fromLines(p?.goals),
  do: fromLines(p?.do),
  dont: fromLines(p?.dont),
  output_format: String(p?.output_format ?? ""),
  extra: Object.fromEntries(
    Object.entries(p ?? {}).filter(([k, x]) => !EDITED.includes(k) && filled(x)),
  ) as Profile,
});

export const blank = (d: AgentDraft = {}) => ({
  key: d.key ?? "",
  name: d.name ?? "",
  description: d.description ?? "",
  harness_key: d.harness_key ?? "chat-safe",
  skills: d.skills ?? [],
  team_ids: d.team_ids ?? [],
  model: d.model ?? null,
  effort: d.model ? (d.effort ?? null) : null,
  can_propose_agents: !!d.can_propose_agents,
  ...profileFields(d.profile),
});
export type AgentValues = ReturnType<typeof blank>;

/**
 * The profile for `PUT /agents`, which replaces the stored one: the filled form fields over the keys
 * the form does not edit (so examples survive an edit). With no field filled it is null, examples or
 * not: the description then becomes the role, as the form says.
 */
export function toProfile(v: AgentValues): Profile | null {
  const edited = {
    role: v.role.trim(),
    goals: toLines(v.goals),
    do: toLines(v.do),
    dont: toLines(v.dont),
    output_format: v.output_format.trim(),
  };
  const given = Object.entries(edited).filter(([, x]) => x.length);
  return given.length ? { ...v.extra, ...Object.fromEntries(given) } : null;
}

/**
 * `GET /agents/{key}` as a draft. oce stores `{role: description || "You are {name}."}` when an agent is
 * saved without a profile; that one is left out (newer servers already send null for it), so the role
 * keeps following the description.
 */
export function draftOf(d: AgentDetailOut, key: string): AgentDraft {
  const p = d.profile;
  const role = (d.description || `You are ${d.user.name}.`).trim(); // as oce derives it
  const derived = !!p && Object.keys(p).length === 1 && p.role === role;
  return {
    key: d.user.agent_key ?? key,
    name: d.user.name,
    description: d.description,
    harness_key: d.harness_key,
    skills: d.skills,
    team_ids: d.team_ids,
    profile: derived ? null : p,
    model: d.model,
    effort: d.effort,
    can_propose_agents: d.can_propose_agents,
  };
}

/**
 * Teams to offer. Agent managers: every team. Team owners: the teams they own, plus the agent's other
 * teams shown locked, since only someone with rights on a team may add or remove it (Cedar checks).
 */
export const teamChoices = (
  teams: { id: string; name: string; key: string }[],
  admin: boolean,
  owns: (id: string) => boolean,
  current: string[],
) =>
  teams
    .filter((t) => admin || owns(t.id) || current.includes(t.id))
    .map((t) => ({ value: t.id, label: t.name, hint: t.key, disabled: !admin && !owns(t.id) }));
