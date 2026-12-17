import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/cn';

export type StatusValue = 'built' | 'in-progress' | 'planned' | 'mixed';
type Lang = 'en' | 'ja';

const LABEL: Record<Lang, Record<StatusValue, string>> = {
  en: { built: 'Built', 'in-progress': 'In progress', planned: 'Planned', mixed: 'Built + Planned' },
  ja: { built: '実装済み', 'in-progress': '実装中', planned: '計画中', mixed: '実装済み + 計画中' },
};

const LEGEND: Record<Lang, [StatusValue, string][]> = {
  en: [
    ['built', 'in the code today'],
    ['in-progress', 'being built now'],
    ['planned', 'in specs only'],
  ],
  ja: [
    ['built', 'コードにある'],
    ['in-progress', '作業中'],
    ['planned', '仕様のみ'],
  ],
};

const COLOR: Record<StatusValue, string> = {
  built: 'var(--status-built)',
  'in-progress': 'var(--status-progress)',
  planned: 'var(--status-planned)',
  mixed: 'var(--status-progress)',
};

function normalize(v: string): StatusValue {
  return (v in COLOR ? v : 'planned') as StatusValue;
}

/** Inline badge (shadcn Badge, outline): <Status value="built" /> — optional children add a short note. */
export function Status({
  value,
  children,
  lang = 'en',
}: {
  value: string;
  children?: ReactNode;
  lang?: Lang;
}) {
  const s = normalize(value);
  return (
    <Badge
      variant="outline"
      className="not-prose gap-1.5 align-middle whitespace-normal"
      style={{ borderColor: `color-mix(in oklch, ${COLOR[s]} 45%, transparent)` }}
    >
      <span className="size-1.5 shrink-0 rounded-full" style={{ background: COLOR[s] }} aria-hidden />
      {LABEL[lang][s]}
      {children ? <span className="font-normal text-fd-muted-foreground">· {children}</span> : null}
    </Badge>
  );
}

/** Sidebar dot (statusBadgesPlugin). */
export function StatusDot({ value, className }: { value: string; className?: string }) {
  const s = normalize(value);
  return (
    <span
      title={LABEL.en[s]}
      aria-label={LABEL.en[s]}
      className={cn('ms-auto size-1.5 shrink-0 rounded-full', className)}
      style={{ background: COLOR[s] }}
    />
  );
}

/** Legend row shown on the home page and in the guide. */
export function StatusLegend({ lang = 'en' }: { lang?: Lang }) {
  return (
    <span className="not-prose flex flex-wrap gap-2">
      {LEGEND[lang].map(([v, note]) => (
        <Status key={v} value={v} lang={lang}>
          {note}
        </Status>
      ))}
    </span>
  );
}
