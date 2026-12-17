import type { Metadata, Viewport } from 'next';
import { IBM_Plex_Mono, IBM_Plex_Sans, IBM_Plex_Sans_JP } from 'next/font/google';
import { Provider } from '@/components/provider';
import { i18n, type Lang } from '@/lib/i18n';
import 'katex/dist/katex.css';
import '../global.css';

// One type family drawn for Latin and Japanese together (IBM Plex), so mixed EN/JA lines share
// stroke, x-height and rhythm; Plex Mono matches it in code. Plex Sans JP has no small subsets,
// so it is not preloaded: the browser fetches only the unicode-range slices a page uses.
const sans = IBM_Plex_Sans({
  subsets: ['latin'],
  weight: ['400', '500', '600', '700'],
  variable: '--font-plex-sans',
  display: 'swap',
});
const jp = IBM_Plex_Sans_JP({
  subsets: ['latin'],
  weight: ['400', '500', '600', '700'],
  variable: '--font-plex-jp',
  display: 'swap',
  preload: false,
});
const mono = IBM_Plex_Mono({
  subsets: ['latin'],
  weight: ['400', '500'],
  variable: '--font-plex-mono',
  display: 'swap',
});

export const metadata: Metadata = {
  title: { template: '%s · DoubleA Docs', default: 'DoubleA Docs' },
  description: 'How DoubleA works: architecture, API, auth, data, agents, knowledge and the math.',
};

export const viewport: Viewport = {
  themeColor: [
    { media: '(prefers-color-scheme: light)', color: '#ffffff' },
    { media: '(prefers-color-scheme: dark)', color: '#0a0a0a' },
  ],
};

export const dynamicParams = false;

export function generateStaticParams() {
  return i18n.languages.map((lang) => ({ lang }));
}

export default async function Layout({ params, children }: LayoutProps<'/[lang]'>) {
  const { lang } = await params;
  return (
    <html lang={lang} className={`${sans.variable} ${jp.variable} ${mono.variable}`} suppressHydrationWarning>
      <body className="flex min-h-screen flex-col">
        <Provider lang={lang as Lang}>{children}</Provider>
      </body>
    </html>
  );
}
