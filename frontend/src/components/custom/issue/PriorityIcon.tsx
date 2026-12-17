import { For, Show } from "solid-js";
import { priorityLabel } from "~/api/types";

/** Linear priority icon: urgent = orange "!", high/medium/low = 3/2/1 filled bars, none = dashes. */
export function PriorityIcon(props: { priority: number; class?: string }) {
  const filled = () => ({ 2: 3, 3: 2, 4: 1 })[props.priority as 2 | 3 | 4] ?? 0;
  return (
    <svg
      viewBox="0 0 14 14"
      class={props.class ?? "size-3.5 shrink-0"}
      role="img"
      aria-label={priorityLabel(props.priority)}
    >
      <Show
        when={props.priority !== 1}
        fallback={
          <>
            <rect x="1" y="1" width="12" height="12" rx="3" fill="#f97316" />
            <rect x="6.25" y="3.5" width="1.5" height="4.5" rx="0.6" fill="white" />
            <rect x="6.25" y="9.2" width="1.5" height="1.5" rx="0.6" fill="white" />
          </>
        }
      >
        <Show
          when={props.priority !== 0}
          fallback={
            <For each={[1.5, 5.75, 10]}>
              {(x) => (
                <rect x={x} y="6.4" width="2.5" height="1.2" rx="0.5" fill="currentColor" opacity="0.5" />
              )}
            </For>
          }
        >
          <For each={[0, 1, 2]}>
            {(i) => (
              <rect
                x={1.5 + i * 4.25}
                y={9 - i * 3}
                width="2.5"
                height={3 + i * 3}
                rx="0.6"
                fill="currentColor"
                opacity={i < filled() ? 1 : 0.25}
              />
            )}
          </For>
        </Show>
      </Show>
    </svg>
  );
}
