/**
 * App URLs from public ids only (R79), like Linear: a UUID never reaches the address bar or the screen.
 * Team `ENG`, issue `ENG-12`, task `ENG-12.3`, project `<name-slug>-<slug_id>` (only the slug_id is read back,
 * so renaming a project keeps its links working).
 */

/** A team's issues; its Active and Backlog tabs are paths (R85): `/team/ENG/active`, `/team/ENG/backlog`. */
export const teamUrl = (key: string, tab?: "all" | "active" | "backlog") =>
  tab && tab !== "all" ? `/team/${key}/${tab}` : `/team/${key}`;
/** A team's planning periods (R84): `/team/ENG/iterations`. */
export const iterationsUrl = (key: string) => `/team/${key}/iterations`;
export const issueUrl = (identifier: string) => `/issue/${identifier}`;

/** A task opens on its issue's page, highlighted, at a path (R85): `/issue/ENG-12/task/ENG-12.3`. */
export const taskUrl = (identifier: string) =>
  `${issueUrl(identifier.slice(0, identifier.lastIndexOf(".")))}/task/${encodeURIComponent(identifier)}`;

/** "Q1 Launch: web app" → "q1-launch-web-app" (non-Latin names give "", and the URL is just the slug_id). */
export const slugify = (s: string) =>
  s
    .normalize("NFKD")
    .replace(/[̀-ͯ]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
    .replace(/-+$/, "");

export const projectUrl = (p: { name: string; slug_id: string }) => {
  const slug = slugify(p.name);
  return `/project/${slug ? `${slug}-` : ""}${p.slug_id}`;
};

/** The slug_id at the end of a `/project/...` segment. */
export const slugIdOf = (segment: string) => segment.slice(-12);

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
/** An old link that still carries a raw id (redirected to the public URL). */
export const isUuid = (s: string) => UUID.test(s);
