'use client';
import { RootProvider } from 'fumadocs-ui/provider/next';
import type { ReactNode } from 'react';
import SearchDialog from '@/components/search';
import { i18nUI, type Lang } from '@/lib/i18n';

export function Provider({ lang, children }: { lang: Lang; children: ReactNode }) {
  return (
    <RootProvider i18n={i18nUI.provider(lang)} search={{ SearchDialog }}>
      {children}
    </RootProvider>
  );
}
