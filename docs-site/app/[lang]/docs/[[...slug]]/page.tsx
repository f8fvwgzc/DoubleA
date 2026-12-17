import type { Metadata } from 'next';
import { notFound } from 'next/navigation';
import { DocsBody, DocsDescription, DocsPage, DocsTitle } from 'fumadocs-ui/layouts/notebook/page';
import { createRelativeLink } from 'fumadocs-ui/mdx';
import { source } from '@/lib/source';
import { getMDXComponents } from '@/components/mdx';
import { OpenAPIPage } from '@/components/api-page';
import { Status, StatusLegend } from '@/components/status';
import { FadeIn } from '@/components/motion';
import { Sources } from '@/components/src';
import { RestIndex } from '@/components/rest-index';
import { SECTIONS, sectionOf } from '@/lib/sections';

type Props = PageProps<'/[lang]/docs/[[...slug]]'>;

export default async function Page(props: Props) {
  const { lang: l, slug } = await props.params;
  const lang = l as 'en' | 'ja';
  const page = source.getPage(slug, lang);
  if (!page) notFound();

  if (page.type === 'openapi') {
    return (
      <DocsPage full>
        <DocsTitle>{page.data.title}</DocsTitle>
        <DocsDescription>{page.data.description}</DocsDescription>
        <DocsBody>
          <OpenAPIPage {...page.data.getOpenAPIPageProps()} />
        </DocsBody>
      </DocsPage>
    );
  }

  const { body: MDX, toc } = await page.data.load();
  const status = page.data.status;
  const key = sectionOf(slug);
  const sec = key ? SECTIONS[key] : undefined;
  const scope = sec
    ? ({ '--sec-light': sec.light, '--sec-dark': sec.dark } as React.CSSProperties)
    : undefined;
  return (
    <DocsPage toc={toc} full={page.data.full} className="section-scope" style={scope}>
      <FadeIn>
        {sec ? <p className="section-eyebrow">{lang === 'ja' ? sec.ja : sec.en}</p> : null}
        <DocsTitle>{page.data.title}</DocsTitle>
        <DocsDescription className="mb-2">{page.data.description}</DocsDescription>
        {status ? (
          <div className="mb-6">
            <Status value={status} lang={lang} />
          </div>
        ) : null}
        <DocsBody>
          <MDX
            components={getMDXComponents({
              a: createRelativeLink(source, page),
              Status: (p: React.ComponentProps<typeof Status>) => <Status lang={lang} {...p} />,
              StatusLegend: () => <StatusLegend lang={lang} />,
              RestIndex: () => <RestIndex lang={lang} />,
              Sources: (p: React.ComponentProps<typeof Sources>) => <Sources lang={lang} {...p} />,
            })}
          />
        </DocsBody>
      </FadeIn>
    </DocsPage>
  );
}

export function generateStaticParams() {
  return source.generateParams();
}

export async function generateMetadata(props: Props): Promise<Metadata> {
  const { lang, slug } = await props.params;
  const page = source.getPage(slug, lang);
  if (!page) notFound();
  return { title: page.data.title, description: page.data.description };
}
