import { createQuery } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

/**
 * Saved views of the workspace (R85): the caller's own and every shared one, by name. A project's work
 * board shows those with its `project_id`. Cached and persisted like other workspace data.
 */
export const useViews = (ws: () => string | null | undefined) =>
  createQuery(() => ({
    queryKey: keys.views(ws() ?? ""),
    queryFn: () => ok(sdk.listViews({ path: { ws_id: ws()! } })),
    enabled: !!ws(),
  }));
