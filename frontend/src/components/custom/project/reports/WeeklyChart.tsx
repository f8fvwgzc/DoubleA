import { createSignal, createUniqueId, For, onCleanup, onMount, Show } from "solid-js";
import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { fmtDay } from "../calendar/dates";
import { clamp, columnPath, niceTicks } from "./chartMath";
import type { Week } from "./stats";

/* Two series, categorical slots 1 and 2 (validated: adjacent CVD ΔE 26.6 light / 27.5 dark). */
const CREATED = "fill-[#257de0] dark:fill-[#338ced]";
const COMPLETED = "fill-[#f47230] dark:fill-[#e76624]";
export const SWATCH = {
  created: "bg-[#257de0] dark:bg-[#338ced]",
  completed: "bg-[#f47230] dark:bg-[#e76624]",
};

const PLOT = 160;
const TOP = 8;
const LEFT = 28;
const AXIS = 22;

const label = (w: Week) => fmtDay(w.start, { month: "short", day: "numeric" });
const text = (w: Week) => t("insights.reports.weekLine", label(w), w.created, w.completed);

/**
 * Created vs completed per week: grouped columns on one axis, hairline grid. Hover picks a week and shows
 * its readout; so does a visually hidden native range input (Tab, then the arrow keys), whose value text
 * screen readers announce. The SVG itself is hidden; the table view (WeeklyTable) has every value.
 */
export function WeeklyChart(props: { weeks: Week[] }) {
  let box: HTMLDivElement | undefined;
  let input: HTMLInputElement | undefined;
  const hintId = createUniqueId();
  const [width, setWidth] = createSignal(640);
  const [active, setActive] = createSignal<number | null>(null);
  onMount(() => {
    const ro = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    if (box) ro.observe(box);
    onCleanup(() => ro.disconnect());
  });
  const n = () => props.weeks.length;
  const ticks = () => niceTicks(Math.max(...props.weeks.flatMap((w) => [w.created, w.completed])));
  const top = () => ticks().at(-1) ?? 1;
  const band = () => Math.max(1, width() - LEFT) / Math.max(1, n());
  const bar = () => clamp((band() * 0.7 - 2) / 2, 2, 24);
  const y = (v: number) => TOP + PLOT - (v / top()) * PLOT;
  const x0 = (k: number) => LEFT + k * band() + (band() - (bar() * 2 + 2)) / 2;
  const every = () => (band() < 26 ? 3 : band() < 46 ? 2 : 1);
  const week = () => (active() === null ? undefined : props.weeks[active()!]);
  const shown = () => props.weeks[active() ?? n() - 1];
  const pick = (e: PointerEvent) => {
    const left = box?.getBoundingClientRect().left ?? 0;
    setActive(clamp(Math.floor((e.clientX - left - LEFT) / band()), 0, n() - 1));
  };
  return (
    <div
      ref={(el) => (box = el)}
      class="relative rounded-md has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-ring/50"
      onPointerMove={pick}
      onPointerLeave={() => {
        if (document.activeElement !== input) setActive(null);
      }}
    >
      <input
        ref={(el) => (input = el)}
        type="range"
        class="sr-only"
        min="0"
        max={n() - 1}
        step="1"
        value={active() ?? n() - 1}
        aria-label={t("insights.reports.weekly")}
        aria-describedby={hintId}
        aria-valuetext={shown() ? text(shown()!) : ""}
        onInput={(e) => setActive(Number(e.currentTarget.value))}
        onFocus={() => setActive(n() - 1)}
        onBlur={() => setActive(null)}
      />
      <span id={hintId} class="sr-only">
        {t("insights.reports.keys")}
      </span>
      <svg width={width()} height={TOP + PLOT + AXIS} aria-hidden="true" class="block overflow-visible">
        <Show when={week()}>
          <rect x={LEFT + active()! * band()} y={TOP} width={band()} height={PLOT} class="fill-accent" />
        </Show>
        <For each={ticks()}>
          {(v) => (
            <g>
              <line
                x1={LEFT}
                x2={width()}
                y1={y(v)}
                y2={y(v)}
                class={v ? "stroke-border" : "stroke-muted-foreground/40"}
              />
              <text
                x={LEFT - 6}
                y={y(v)}
                dy="0.32em"
                text-anchor="end"
                class="fill-muted-foreground text-[10px] tabular-nums"
              >
                {fmtNumber(v)}
              </text>
            </g>
          )}
        </For>
        <For each={props.weeks}>
          {(w, k) => (
            <g>
              <path d={columnPath(x0(k()), y(w.created), bar(), y(0) - y(w.created))} class={CREATED} />
              <path
                d={columnPath(x0(k()) + bar() + 2, y(w.completed), bar(), y(0) - y(w.completed))}
                class={COMPLETED}
              />
              <Show when={(n() - 1 - k()) % every() === 0}>
                <text
                  x={LEFT + (k() + 0.5) * band()}
                  y={TOP + PLOT + 15}
                  text-anchor="middle"
                  class="fill-muted-foreground text-[10px]"
                >
                  {label(w)}
                </text>
              </Show>
            </g>
          )}
        </For>
      </svg>
      <Show when={week()}>
        {(w) => (
          <div
            aria-hidden="true"
            class="pointer-events-none absolute top-0 z-10 flex -translate-x-1/2 flex-col gap-1 rounded-md border bg-popover px-2.5 py-2 text-xs text-popover-foreground shadow-md"
            style={{ left: `${clamp(LEFT + (active()! + 0.5) * band(), 72, width() - 72)}px` }}
          >
            <span class="text-muted-foreground">{t("insights.reports.weekOf", label(w()))}</span>
            <Readout swatch={SWATCH.created} value={w().created} name={t("insights.reports.created")} />
            <Readout swatch={SWATCH.completed} value={w().completed} name={t("insights.reports.completed")} />
          </div>
        )}
      </Show>
    </div>
  );
}

/** Tooltip row: a short line key in the series color, the value first (strong), then the name. */
function Readout(props: { swatch: string; value: number; name: string }) {
  return (
    <span class="flex items-center gap-2 whitespace-nowrap">
      <span class={`h-0.5 w-3 rounded-full ${props.swatch}`} />
      <span class="font-semibold tabular-nums">{fmtNumber(props.value)}</span>
      <span class="text-muted-foreground">{props.name}</span>
    </span>
  );
}
