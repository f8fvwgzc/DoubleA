import type { TeamCreate } from "~/api/types";
import { t } from "~/i18n";
import { DEFAULT_COLOR } from "./ColorSwatches";
import type { Checked } from "./formKit";

/* Create-team form state and checks. No zod here: the dialog lives in the eager app shell. */

export const EMPTY = { name: "", key: "", color: DEFAULT_COLOR, description: "" };
export type TeamForm = typeof EMPTY;
/** Fields in screen order: the first one with an error gets focus. */
export const TEAM_FIELDS = ["name", "key", "color", "description"] as const;
/** The server's rule for a team key (zTeamCreate): 2–10 of A–Z / 0–9, starting with a letter. */
export const KEY_RE = /^[A-Z][A-Z0-9]{1,9}$/;

/**
 * A key suggested from the team name, like Linear: initials of several words ("Spring workspace" → "SW"),
 * else the first three letters ("Platform" → "PLA"). Accents are dropped ("Équipe" → "EQU"); a name with
 * no Latin letters (Japanese) gives "", and the user types the key.
 */
export function keyFromName(name: string): string {
  const words =
    name
      .normalize("NFKD")
      .replace(/[̀-ͯ]/g, "") // combining accents left by NFKD
      .toUpperCase()
      .match(/[A-Z0-9]+/g) ?? [];
  const initials = words
    .map((w) => w[0])
    .join("")
    .replace(/^[0-9]+/, "");
  if (words.length > 1 && initials.length >= 2) return initials.slice(0, 10);
  const word = words.join("").replace(/^[0-9]+/, "");
  return word.length >= 2 ? word.slice(0, 3) : "";
}

/** What the form sends: trimmed, an empty description as null. */
export const toBody = (f: TeamForm): TeamCreate => ({
  name: f.name.trim(),
  key: f.key.trim(),
  color: f.color,
  description: f.description.trim() || null,
});

/* zod (~25 KB) loads on the dialog's first open, not with the app shell. */
export const loadTeamRules = () => import("./teamRules");

export async function validateTeam(f: TeamForm): Promise<Checked<TeamCreate>> {
  const body = toBody(f);
  const loaded = await loadTeamRules().catch(() => null);
  if (loaded) return loaded.checkTeam(body);
  // zod chunk unreachable (offline, or gone after a deploy): keep the rules that matter.
  if (!body.name) return { ok: false, errors: { name: t("org.createTeam.nameRequired") } };
  if (!body.key) return { ok: false, errors: { key: t("org.createTeam.keyRequired") } };
  if (!KEY_RE.test(body.key)) return { ok: false, errors: { key: t("org.createTeam.keyInvalid") } };
  return { ok: true, data: body };
}
