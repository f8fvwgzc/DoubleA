import { DocsLayout } from 'fumadocs-ui/layouts/notebook';
import { source } from '@/lib/source';
import { baseOptions } from '@/lib/layout.shared';
import type { Lang } from '@/lib/i18n';

// GitBook-style: one full-width top bar (logo, search, section tabs, language, theme),
// the section's page tree on the left, "on this page" on the right.
export default async function Layout({ params, children }: LayoutProps<'/[lang]/docs'>) {
  const { lang } = await params;
  const base = baseOptions(lang as Lang);
  return (
    <DocsLayout
      {...base}
      tree={source.getPageTree(lang)}
      nav={{ ...base.nav, mode: 'top' }}
      tabMode="navbar"
      sidebar={{ collapsible: true }}
    >
      {children}
    </DocsLayout>
  );
}
