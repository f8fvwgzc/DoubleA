import { createQuery, keepPreviousData } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

/** Hybrid search (context-svc: full-text + code + graph legs, RRF), filtered by Cedar in work-svc. */
export const useSearch = (ws: () => string | null | undefined, q: () => string) =>
  createQuery(() => ({
    queryKey: keys.search(ws() ?? "", q()),
    queryFn: () => ok(sdk.search({ path: { ws_id: ws()! }, query: { q: q(), limit: 30 } })),
    enabled: !!ws() && q().trim().length > 1,
    placeholderData: keepPreviousData,
    staleTime: 30_000,
  }));
