import { Switch, Match } from "solid-js";
import { statusLabel, type Status } from "~/api/types";

/** Linear-style workflow icons (14px). Colors come from the status. */
export const STATUS_COLOR: Record<Status, string> = {
  Backlog: "#9ca3af",
  Ready: "#64748b",
  InProgress: "#eab308",
  Waiting: "#f97316",
  Hold: "#e5484d",
  Done: "#6366f1",
  Canceled: "#9ca3af",
};

export function StatusIcon(props: { status: Status; class?: string }) {
  const c = () => STATUS_COLOR[props.status];
  return (
    <svg
      viewBox="0 0 14 14"
      class={props.class ?? "size-3.5 shrink-0"}
      aria-label={statusLabel(props.status)}
      role="img"
    >
      <Switch>
        <Match when={props.status === "Backlog"}>
          <circle cx="7" cy="7" r="6" fill="none" stroke={c()} stroke-width="1.5" stroke-dasharray="2 1.6" />
        </Match>
        <Match when={props.status === "Ready"}>
          <circle cx="7" cy="7" r="6" fill="none" stroke={c()} stroke-width="1.5" />
        </Match>
        <Match when={props.status === "InProgress"}>
          <circle cx="7" cy="7" r="6" fill="none" stroke={c()} stroke-width="1.5" />
          <path d="M7 3.5 A3.5 3.5 0 0 1 7 10.5 Z" fill={c()} />
        </Match>
        <Match when={props.status === "Waiting"}>
          <circle cx="7" cy="7" r="6" fill="none" stroke={c()} stroke-width="1.5" />
          <rect x="4.8" y="4.5" width="1.4" height="5" rx="0.4" fill={c()} />
          <rect x="7.8" y="4.5" width="1.4" height="5" rx="0.4" fill={c()} />
        </Match>
        <Match when={props.status === "Hold"}>
          <circle cx="7" cy="7" r="6" fill="none" stroke={c()} stroke-width="1.5" />
          <rect x="4.75" y="4.75" width="4.5" height="4.5" rx="0.8" fill={c()} />
        </Match>
        <Match when={props.status === "Done"}>
          <circle cx="7" cy="7" r="6.5" fill={c()} />
          <path
            d="M4.2 7.2 6.1 9 9.8 5.2"
            fill="none"
            stroke="white"
            stroke-width="1.5"
            stroke-linecap="round"
          />
        </Match>
        <Match when={props.status === "Canceled"}>
          <circle cx="7" cy="7" r="6.5" fill={c()} />
          <path d="M5 5 9 9M9 5 5 9" stroke="white" stroke-width="1.5" stroke-linecap="round" />
        </Match>
      </Switch>
    </svg>
  );
}
