import { Show, type ParentProps } from "solid-js";
import { useSession } from "~/lib/session";

/** Renders children only when NON_AGENTIC=FALSE. Wrap every agentic button, panel and route. */
export function Agentic(props: ParentProps) {
  const s = useSession();
  return <Show when={s.agentic()}>{props.children}</Show>;
}
