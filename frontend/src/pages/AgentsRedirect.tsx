import { Show } from "solid-js";
import { Navigate, useLocation, useParams } from "@solidjs/router";
import { useConfig } from "~/api/queries/session";
import { chatPath, isChatNumber } from "~/lib/chat/paths";
import { useSession } from "~/lib/session";
import NotFound from "./NotFound";

/**
 * Old `/agents` and `/agents/<number>` links (before R85) go to `/agent…`, keeping the query and hash.
 * NON_AGENTIC=TRUE: answers like an unknown route, never revealing the agentic address (same gate as AgentsPage).
 */
export default function AgentsRedirect() {
  const s = useSession();
  const config = useConfig();
  const params = useParams<{ number?: string }>();
  const loc = useLocation();
  const to = () => {
    const n = params.number === undefined ? undefined : Number(params.number);
    return chatPath(isChatNumber(n) ? n : undefined) + loc.search + loc.hash;
  };
  return (
    <Show
      when={s.agentic()}
      fallback={
        <Show when={config.isSuccess}>
          <NotFound />
        </Show>
      }
    >
      <Navigate href={to()} />
    </Show>
  );
}
