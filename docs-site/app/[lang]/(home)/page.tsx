import Link from 'next/link';
import { ArrowRight } from 'lucide-react';
import { i18n, type Lang } from '@/lib/i18n';
import { SystemDiagram } from '@/components/home/system-diagram';
import { Chapters } from '@/components/home/chapters';
import { StatusLegend } from '@/components/status';
import { Button } from '@/components/ui/button';
import { FadeIn } from '@/components/motion';
import generated from '@/data/generated.json';

export function generateStaticParams() {
  return i18n.languages.map((lang) => ({ lang }));
}

const COPY = {
  en: {
    title: 'How DoubleA works',
    lead: 'A Linear-style planner with an optional agent layer, explained step by step from the code.',
    start: 'Start here',
    api: 'API reference',
    caption: 'One request: browser → ingress → work-svc, which alone calls the other services.',
    chapters: 'Nine chapters',
    facts: 'Counted from the code at build time',
    ops: 'REST operations',
    rpc: 'JSON-RPC methods',
    services: 'services',
  },
  ja: {
    title: 'DoubleA の仕組み',
    lead: 'エージェント機能を選べる Linear 型のプランナーを、コードから一歩ずつ解説します。',
    start: 'ここから読む',
    api: 'API リファレンス',
    caption: '1 つのリクエスト：ブラウザ → イングレス → work-svc。他のサービスを呼ぶのは work-svc だけです。',
    chapters: '9 つの章',
    facts: 'ビルド時にコードから数えた値',
    ops: 'REST オペレーション',
    rpc: 'JSON-RPC メソッド',
    services: 'サービス',
  },
} satisfies Record<Lang, Record<string, string>>;

export default async function HomePage({ params }: PageProps<'/[lang]'>) {
  const lang = (await params).lang as Lang;
  const c = COPY[lang];
  const rpc = generated.rpc;
  const rpcCount = rpc['work-svc'].length + rpc['context-svc'].length + rpc['oce-svc'].length;
  return (
    <main className="mx-auto w-full max-w-6xl px-5 pt-14 pb-24 sm:px-8 lg:pt-20">
      <section className="grid items-center gap-10 lg:grid-cols-[1fr_1.15fr] lg:gap-14">
        <FadeIn>
          <h1 className="text-[2.5rem] leading-[1.08] font-semibold tracking-[-0.035em] text-balance sm:text-[3.25rem]">
            {c.title}
          </h1>
          <p className="mt-5 max-w-md text-lg leading-relaxed text-fd-muted-foreground">{c.lead}</p>
          <div className="mt-8 flex flex-wrap items-center gap-3">
            <Button asChild size="lg" className="rounded-lg shadow-sm">
              <Link href={`/${lang}/docs`}>
                {c.start}
                <ArrowRight />
              </Link>
            </Button>
            <Button asChild size="lg" variant="outline" className="rounded-lg">
              <Link href={`/${lang}/docs/api`}>{c.api}</Link>
            </Button>
          </div>
          <div className="mt-8">
            <StatusLegend lang={lang} />
          </div>
        </FadeIn>
        <FadeIn delay={0.1}>
          <div className="rounded-2xl border border-fd-border/70 bg-fd-card/60 p-3 shadow-[0_1px_2px_rgba(0,0,0,0.04),0_8px_24px_-12px_rgba(0,0,0,0.12)] sm:p-4">
            <SystemDiagram caption={c.caption} />
          </div>
        </FadeIn>
      </section>

      <section className="mt-20">
        <div className="mb-4 flex items-baseline justify-between gap-4">
          <h2 className="text-xl font-semibold tracking-[-0.015em]">{c.chapters}</h2>
          <p className="text-xs text-fd-muted-foreground">{c.facts}</p>
        </div>
        <dl className="mb-8 flex flex-wrap gap-x-10 gap-y-3 text-sm">
          <div>
            <dt className="text-fd-muted-foreground">{c.ops}</dt>
            <dd className="text-2xl font-semibold tabular-nums">{generated.openapi.operations}</dd>
          </div>
          <div>
            <dt className="text-fd-muted-foreground">{c.rpc}</dt>
            <dd className="text-2xl font-semibold tabular-nums">
              {rpcCount}
              <span className="ml-2 text-sm font-normal text-fd-muted-foreground">
                {rpc['work-svc'].length} · {rpc['context-svc'].length} · {rpc['oce-svc'].length} / 3{' '}
                {c.services}
              </span>
            </dd>
          </div>
        </dl>
        <Chapters lang={lang} />
      </section>
    </main>
  );
}
