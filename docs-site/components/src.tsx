import { Children, type ReactNode } from 'react';
import { ChevronRight, FileCode2, Folder } from 'lucide-react';
import { repoUrl } from '@/lib/shared';

/**
 * A repo file or folder the page describes: <Src path="services/work-svc/app/main.py" line={12} />.
 * `pnpm docs:check` fails when the path no longer exists. Links only when `repoUrl` is set.
 */
export function Src({ path, line, children }: { path: string; line?: number; children?: ReactNode }) {
  const isDir = path.endsWith('/');
  const Icon = isDir ? Folder : FileCode2;
  const label = `${path}${line ? `:${line}` : ''}`;
  const inner = (
    <>
      <Icon className="size-3.5 shrink-0 opacity-70" aria-hidden />
      <code className="!bg-transparent !p-0 !text-[0.8rem]">{label}</code>
      {children ? <span className="text-fd-muted-foreground">— {children}</span> : null}
    </>
  );
  const cls =
    'not-prose inline-flex max-w-full items-center gap-1.5 rounded-md border bg-fd-card px-1.5 py-0.5 align-middle text-sm';
  if (!repoUrl) return <span className={cls}>{inner}</span>;
  const href = `${repoUrl}/${isDir ? 'tree' : 'blob'}/main/${path}${line ? `#L${line}` : ''}`;
  return (
    <a href={href} className={`${cls} hover:bg-fd-accent`}>
      {inner}
    </a>
  );
}

/** "Files this page describes" box at the top of a page; folds away when the list is long. */
export function Sources({ children, lang = 'en' }: { children: ReactNode; lang?: 'en' | 'ja' }) {
  const count = Children.count(children);
  const label = lang === 'ja' ? 'このページの情報源' : 'Source of truth';
  const files = lang === 'ja' ? `${count} 件` : `${count} ${count === 1 ? 'path' : 'paths'}`;
  return (
    <details open={count <= 4} className="not-prose group my-4 rounded-lg border bg-fd-card text-sm">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs font-medium text-fd-muted-foreground select-none [&::-webkit-details-marker]:hidden">
        <ChevronRight
          className="size-3.5 transition-transform duration-150 group-open:rotate-90"
          aria-hidden
        />
        {label}
        <span className="font-normal tabular-nums opacity-70">· {files}</span>
      </summary>
      <div className="flex flex-wrap gap-1.5 px-3 pb-3">{children}</div>
    </details>
  );
}
