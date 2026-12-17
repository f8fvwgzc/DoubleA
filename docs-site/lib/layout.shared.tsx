import type { BaseLayoutProps } from 'fumadocs-ui/layouts/shared';
import type { Lang } from './i18n';

function Logo() {
  return (
    <span className="flex items-center gap-2 font-semibold tracking-tight">
      <svg viewBox="0 0 24 24" className="size-6" aria-hidden>
        <rect width="24" height="24" rx="6" className="fill-fd-foreground" />
        <path
          d="M6.5 17 10 7h1.6l3.5 10M8 13.2h5.2M13.6 17 17 7"
          className="stroke-fd-background"
          strokeWidth="1.7"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="none"
        />
      </svg>
      DoubleA <span className="font-normal text-fd-muted-foreground">Docs</span>
    </span>
  );
}

export function baseOptions(lang: Lang): BaseLayoutProps {
  return {
    nav: { title: <Logo />, url: `/${lang}` },
    themeSwitch: { mode: 'light-dark-system' },
  };
}
