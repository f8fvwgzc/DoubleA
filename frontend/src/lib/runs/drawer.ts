import { useSearchParams } from "@solidjs/router";
import { useQueryClient } from "@tanstack/solid-query";
import { failed } from "~/api/mutations/feedback";
import { runQuery, type RunRef } from "~/api/queries/runs";
import { keys } from "~/api/keys";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";

/**
 * The run live view is a drawer driven by `?run=<number>` (the public "Run #12", R79), so it survives a
 * reload, can be linked, and opens from anywhere (issue page, task "Run", agents page) without shared
 * state. Old links hold the run's id instead: the drawer opens them and puts the number in the URL.
 */
export function useRunDrawer() {
  const [params, setParams] = useSearchParams();
  const qc = useQueryClient();
  const s = useSession();
  const ref = () => (typeof params.run === "string" && params.run ? params.run : undefined);
  /** Remember number → id (no lookup needed), then show `?run=<number>`. */
  const show = (run: RunRef, replace = false) => {
    qc.setQueryData(keys.runNumber(s.wsId() ?? "", run.number), { id: run.id, number: run.number });
    setParams({ run: String(run.number) }, { replace });
  };
  return {
    /** What `?run=` holds: a run number, or the id of an old link. */
    ref,
    number: () => {
      const r = ref();
      return r && /^[1-9]\d{0,8}$/.test(r) ? Number(r) : undefined;
    },
    open: (run: RunRef) => show(run),
    /** For callers that only know the run's id (the chat's `done` event, a proposal): look it up first. */
    openById: (id: string) =>
      qc.fetchQuery(runQuery(id)).then(show, (e: unknown) => failed(t("sync.failed.runOpen"), e)),
    /** An old `?run=<id>` link → `?run=<number>`, in place (no new history entry). */
    fixLink: (run: RunRef) => show(run, true),
    close: () => setParams({ run: undefined }),
  };
}
