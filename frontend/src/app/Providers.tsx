import type { ParentProps } from "solid-js";
import { PersistQueryClientProvider } from "@tanstack/solid-query-persist-client";
import { persistOptions, queryClient } from "~/lib/persist";
import { SessionProvider } from "~/lib/session";

/** TanStack Query with the IndexedDB-persisted cache (R16), then the session (me, role, Cedar permissions). */
export function Providers(props: ParentProps) {
  return (
    <PersistQueryClientProvider
      client={queryClient}
      persistOptions={persistOptions}
      // Paint from disk, then refetch once: drops optimistic rows saved to disk mid-flight (temp ids).
      onSuccess={() => void queryClient.invalidateQueries()}
    >
      <SessionProvider>{props.children}</SessionProvider>
    </PersistQueryClientProvider>
  );
}
