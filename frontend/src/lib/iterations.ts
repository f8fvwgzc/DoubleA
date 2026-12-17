import type { Iteration, Team } from "~/api/types";
import { lang, t } from "~/i18n";
import type { useSession } from "~/lib/session";

type Session = ReturnType<typeof useSession>;

/**
 * Cedar `team.update` (R83): the team's owner or a workspace admin, never in read-only mode. Gates the
 * sidebar gear, the team settings dialog and the iteration buttons (the server still has the last word).
 */
export const canManageTeam = (s: Session, team: Team | undefined) =>
  !!team &&
  !s.readOnly() &&
  (s.teamRole(team.id) === "owner" || team.my_role === "owner" || s.me()?.role === "workspace_admin");

/** "Iteration 21", or the name someone gave it. */
export const iterationName = (it: Pick<Iteration, "name" | "number">) =>
  it.name || t("iterations.item.name", it.number);

/** A calendar day (`2026-12-17`, no time zone) in the reader's language: "Dec 17" or "Dec 17, 2026". */
export const fmtDay = (iso: string, withYear = false) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString(lang(), {
    month: "short",
    day: "numeric",
    ...(withYear ? { year: "numeric" } : {}),
  });

/** "Dec 19 – Jan 1"; years appear when the period isn't all in this year. */
export const fmtSpan = (start: string, end: string) => {
  const year = String(new Date().getFullYear());
  const y = start.slice(0, 4) !== year || end.slice(0, 4) !== year;
  return `${fmtDay(start, y)} – ${fmtDay(end, y)}`;
};

/** `2026-12-17` plus `n` days, as a calendar day. */
export const addDays = (iso: string, n: number) => {
  const d = new Date(`${iso}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
};

/** Today as a calendar day in the browser's zone. */
export const todayIso = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

/** Open = not closed: what an issue may join and what "the next iteration" is picked from. */
export const openIterations = (list: Iteration[]) =>
  list
    .filter((i) => i.state === "current" || i.state === "planned")
    .toSorted((a, b) => a.starts_on.localeCompare(b.starts_on));
