import Link from 'next/link';
import { source } from '@/lib/source';
import data from '@/data/generated.json';

/** Lists the generated REST tag pages (fumadocs-openapi, one page per OpenAPI tag) with their operation counts. */
export function RestIndex({ lang = 'en' }: { lang?: 'en' | 'ja' }) {
  const spec = data.openapi as { tags?: Record<string, number> };
  const pages = source
    .getPages(lang)
    .filter((p) => p.type === 'openapi')
    .sort((a, b) => String(a.data.title).localeCompare(String(b.data.title)));
  return (
    <div className="not-prose my-6 grid gap-x-6 sm:grid-cols-2">
      {pages.map((p) => {
        const n = spec.tags?.[p.url.split('/').pop() ?? ''];
        return (
          <Link
            key={p.url}
            href={p.url}
            className="flex items-baseline justify-between gap-3 border-t border-fd-border/70 py-2.5 text-sm transition-colors duration-150 hover:text-(--sec)"
          >
            <span className="font-medium">{p.data.title}</span>
            {n ? <span className="text-xs text-fd-muted-foreground tabular-nums">{n}</span> : null}
          </Link>
        );
      })}
    </div>
  );
}
