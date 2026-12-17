import { createContext, useContext, type ParentProps } from "solid-js";
import type { Issue, Project, Team } from "~/api/types";

/**
 * What every project tab reads (R85). `ProjectLayout` resolves the project once from the URL and
 * provides it, so the Overview, Work board, Calendar, Reports and Retrospective pages never look it up again.
 */
export type ProjectCtx = {
  /** The resolved project: always set inside the provider. */
  project: () => Project;
  team: () => Team | undefined;
  /** This project's issues, filtered in memory from the workspace list (Linear-style, instant). */
  issues: () => Issue[];
  /** True until the workspace issue list has loaded once (no IndexedDB copy yet). */
  loading: () => boolean;
  /**
   * True when the issue list failed and nothing is cached: the layout then shows the error and Retry
   * instead of the tab, so no tab shows a false "no issues".
   */
  error: () => boolean;
  /** Load the issue list again. */
  retry: () => void;
  /** The project's public URL (`projectUrl`); tabs live under it: `${base}/work`, `${base}/calendar/2026-12`. */
  base: () => string;
};

const Ctx = createContext<ProjectCtx>();

export function ProjectProvider(props: ParentProps<{ value: ProjectCtx }>) {
  return <Ctx.Provider value={props.value}>{props.children}</Ctx.Provider>;
}

export function useProjectCtx(): ProjectCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("ProjectProvider missing: render project tabs inside ProjectLayout");
  return c;
}
