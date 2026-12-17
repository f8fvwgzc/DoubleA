import type { Project, Team } from "~/api/types";
import { t } from "~/i18n";
import { projectUrl, teamUrl } from "~/lib/links";
import type { Crumb } from "~/lib/page-meta";

/** The project page's tabs (R85), each its own route under the project's public URL. */
export type ProjectTab = "overview" | "work" | "calendar" | "reports" | "retrospective";

/** Order of the tab bar; `path` is appended to the project URL ("" is the Overview). */
export const PROJECT_TABS: readonly { id: ProjectTab; path: string }[] = [
  { id: "overview", path: "" },
  { id: "work", path: "/work" },
  { id: "calendar", path: "/calendar" },
  { id: "reports", path: "/reports" },
  { id: "retrospective", path: "/retrospective" },
];

/** Translated tab name; call it in JSX or an accessor so it follows the language. */
export const tabLabel = (id: ProjectTab) => t(`project.tabs.${id}`);

/** `/project/web-app-1a54d0637073/work/view/9` → `/work/view/9` (what follows the project segment). */
export const subPathOf = (pathname: string) => /^\/project\/[^/]+(\/.*)?$/.exec(pathname)?.[1] ?? "";

/** Which tab a pathname shows: `/project/x/calendar/2026-12` → "calendar"; anything else is the Overview. */
export const tabOf = (pathname: string): ProjectTab => {
  const first = `/${subPathOf(pathname).split("/")[1] ?? ""}`;
  return PROJECT_TABS.find((tab) => tab.path === first)?.id ?? "overview";
};

/** A tab's URL from the project's base URL (`projectUrl`). */
export const tabUrl = (base: string, id: ProjectTab) =>
  base + (PROJECT_TABS.find((tab) => tab.id === id)?.path ?? "");

/** Header breadcrumbs down to the project: Projects › Team › Project (each a link). */
export const projectCrumbs = (p: Project, team: Team | undefined): Crumb[] => [
  { label: t("routes.projects"), href: "/projects" },
  ...(team ? [{ label: team.name, href: teamUrl(team.key) }] : []),
  { label: p.name, href: projectUrl(p) },
];
