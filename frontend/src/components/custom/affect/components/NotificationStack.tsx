/*
 * NotificationStack – ported from affectUI "Notification Stack" (clean style).
 * Source: https://www.affectui.com/components/notification-stack
 *         https://github.com/flohoeller/affectui/blob/main/components/notification-stack-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { createEffect, createMemo, createSignal, For, on, onCleanup } from "solid-js";
import { cn } from "~/lib/utils";
import { NoticeCard, PEEK } from "./NoticeCard";

export type NoticePattern = "orbit" | "grid" | "rays";

export type Notice = {
  id: string;
  /** Small label in the pill, e.g. "Assigned" */
  badge?: string;
  title: string;
  text: string;
  /** Who it is about – a small avatar before the pill (DoubleA addition) */
  actor?: { name: string; src?: string };
  action?: { label: string; href?: string; onClick?: () => void; external?: boolean };
  /** Line art in the top-right corner */
  pattern?: NoticePattern;
};

export type NotificationStackProps = {
  notices: Notice[];
  /** Called after a notice was dismissed */
  onDismiss?: (notice: Notice) => void;
  class?: string;
};

/** Notices stacked behind each other: only the front card can be read, dismissing it brings up the next */
export function NotificationStack(props: NotificationStackProps) {
  // New notices from the parent join the stack; dismissed ones stay gone
  const removed = new Set<string>();
  const [items, setItems] = createSignal(props.notices);
  createEffect(
    on(
      () => props.notices,
      (list) => setItems(list.filter((n) => !removed.has(n.id))),
      { defer: true },
    ),
  );
  const [leaving, setLeaving] = createSignal<ReadonlySet<string>>(new Set());
  const [heights, setHeights] = createSignal<Record<string, number>>({});
  const visible = createMemo(() => items().filter((n) => !leaving().has(n.id)));
  const behind = () => Math.min(visible().length - 1, 2);
  // The front card's height sets the height of the stack
  const front = () => {
    const first = visible()[0];
    return first ? (heights()[first.id] ?? 0) : 0;
  };

  const timers = new Set<number>();
  onCleanup(() => timers.forEach((t) => window.clearTimeout(t)));

  const dismiss = (notice: Notice) => {
    setLeaving((s) => new Set(s).add(notice.id));
    props.onDismiss?.(notice);
    const t = window.setTimeout(() => {
      timers.delete(t);
      removed.add(notice.id);
      setItems((list) => list.filter((n) => n.id !== notice.id));
      setLeaving((s) => {
        const next = new Set(s);
        next.delete(notice.id);
        return next;
      });
    }, 320);
    timers.add(t);
  };

  const measure = (id: string, h: number) => setHeights((all) => (all[id] === h ? all : { ...all, [id]: h }));

  return (
    <section
      aria-label="Notifications"
      style={{ height: `${visible().length ? front() + behind() * PEEK : 0}px` }}
      class={cn(
        "relative w-full max-w-[380px] text-left text-[13px] leading-5 transition-[height] duration-[460ms] ease-[cubic-bezier(0.22,1,0.36,1)] motion-reduce:transition-none",
        props.class,
      )}
    >
      <For each={items()}>
        {(notice) => {
          const index = () => visible().findIndex((n) => n.id === notice.id);
          return (
            <NoticeCard
              notice={notice}
              // -1: on its way out
              depth={index()}
              front={front()}
              height={heights()[notice.id]}
              onMeasure={(h) => measure(notice.id, h)}
              onDismiss={() => dismiss(notice)}
            />
          );
        }}
      </For>
    </section>
  );
}
