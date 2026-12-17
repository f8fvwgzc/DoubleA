/*
 * Checklist – read-only React port of affectUI "Progress Tracker" (clean style).
 * Source: https://www.affectui.com/components/progress-tracker
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ./LICENSE.
 * Rewritten for React + Tailwind in the DoubleA docs: shows a plan's real boxes, no toggling.
 */
import { Check } from 'lucide-react';
import { cn } from '@/lib/cn';
import { SURFACE } from './tones';

export type ChecklistItem = { label: string; done?: boolean; note?: string };

const EASE = 'ease-[cubic-bezier(0.22,1,0.36,1)]';

/** <Checklist title="oce-svc plan" items={[{ label: 'Runs table', done: true }, …]} /> */
export function Checklist({
  title,
  items,
  className,
}: {
  title: string;
  items: ChecklistItem[];
  className?: string;
}) {
  const done = items.filter((i) => i.done).length;
  const total = items.length;
  return (
    <figure
      className={cn(
        'not-prose my-6 w-full max-w-md px-1.5 pt-3.5 pb-1.5 text-[13px] leading-5',
        SURFACE,
        className,
      )}
    >
      <figcaption className="flex items-baseline justify-between gap-3 px-2.5">
        <span className="min-w-0 truncate text-[15px] leading-6 font-medium text-fd-foreground">{title}</span>
        <span className="text-xs whitespace-nowrap text-fd-muted-foreground tabular-nums">
          <span className="text-fd-foreground/90">{done}</span>/{total}
        </span>
      </figcaption>
      <progress className="sr-only" max={total} value={done} aria-label={title} />
      <div
        aria-hidden
        className="relative mx-2.5 mt-2.5 mb-2 h-1 overflow-hidden rounded-[2px] bg-black/[0.06] dark:bg-white/[0.08]"
      >
        <span
          className={cn(
            'checklist-bar absolute inset-0 origin-left rounded-[inherit] bg-(--sec,#0060e2)',
            EASE,
          )}
          style={{ transform: `scaleX(${total ? done / total : 0})` }}
        />
      </div>
      <ul className="m-0 grid list-none p-0">
        {items.map((item, i) => (
          <li
            key={item.label}
            className="fade-in flex items-center gap-2.5 rounded-md px-2.5 py-1.5"
            style={{ animationDelay: `${120 + Math.min(i, 12) * 50}ms` }}
          >
            <span
              aria-hidden
              className={cn(
                'grid size-4 flex-none place-items-center rounded-full',
                item.done
                  ? 'bg-(--sec,#0060e2) text-white'
                  : 'shadow-[inset_0_0_0_1px_rgba(0,0,0,0.2)] dark:shadow-[inset_0_0_0_1px_rgba(255,255,255,0.24)]',
              )}
            >
              {item.done ? <Check className="size-3" strokeWidth={2.6} /> : null}
            </span>
            <span
              className={cn(
                'min-w-0 flex-1',
                item.done && 'text-fd-muted-foreground line-through decoration-1',
              )}
            >
              {item.label}
              <span className="sr-only">{item.done ? ' (done)' : ' (open)'}</span>
            </span>
            {item.note ? <span className="text-xs text-fd-muted-foreground">{item.note}</span> : null}
          </li>
        ))}
      </ul>
    </figure>
  );
}
