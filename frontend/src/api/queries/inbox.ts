import { createQuery } from "@tanstack/solid-query";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

export const useNotifications = (ws: () => string | null | undefined) =>
  createQuery(() => ({
    queryKey: keys.notifications(ws() ?? ""),
    queryFn: () => ok(sdk.listNotifications({ path: { ws_id: ws()! } })),
    enabled: !!ws(),
  }));
