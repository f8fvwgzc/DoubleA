import Link from 'next/link';
import { ArrowRight } from 'lucide-react';
import { SECTIONS, type SectionKey } from '@/lib/sections';
import { SectionIcon } from '@/components/section-icon';
import type { Lang } from '@/lib/i18n';
import { Stagger, StaggerItem } from '@/components/motion';

const BLURB: Record<SectionKey, { en: string; ja: string }> = {
  overview: { en: 'Services, ports and who calls whom.', ja: 'サービス、ポート、呼び出し関係。' },
  api: {
    en: 'REST, JSON-RPC and realtime, with real payloads.',
    ja: 'REST、JSON-RPC、リアルタイム。実際のペイロード付き。',
  },
  auth: {
    en: 'Tokens, roles and Cedar deciding every request.',
    ja: 'トークン、ロール、すべてのリクエストを判定する Cedar。',
  },
  data: {
    en: 'Tables, migrations, indexes, Redis and events.',
    ja: 'テーブル、マイグレーション、インデックス、Redis、イベント。',
  },
  config: {
    en: 'Run it locally today; AKS and Terraform later.',
    ja: '今はローカルで実行、AKS と Terraform は今後。',
  },
  agents: {
    en: 'Runs, tools, prompts and live control in oce-svc.',
    ja: 'oce-svc の実行、ツール、プロンプト、ライブ操作。',
  },
  knowledge: {
    en: 'The graph, code indexing and hybrid search.',
    ja: 'グラフ、コードのインデックス、ハイブリッド検索。',
  },
  reliability: {
    en: 'The 99.9 % target and how it would be met.',
    ja: '99.9 % の目標と、それを満たす方法。',
  },
  math: { en: 'RRF, BM25, HNSW, PageRank, SLOs and more.', ja: 'RRF、BM25、HNSW、PageRank、SLO など。' },
};

export function Chapters({ lang }: { lang: Lang }) {
  const keys = Object.keys(SECTIONS) as SectionKey[];
  return (
    <Stagger className="grid gap-x-8 sm:grid-cols-2">
      {keys.map((key, i) => {
        const s = SECTIONS[key];
        return (
          <StaggerItem key={key} index={i}>
            <Link
              href={`/${lang}/docs/${key}`}
              className="group flex items-start gap-4 border-t border-fd-border/70 py-4 transition-colors duration-150 hover:bg-fd-accent/40 sm:px-2"
              style={{ '--c-light': s.light, '--c-dark': s.dark } as React.CSSProperties}
            >
              <span className="w-5 pt-0.5 text-right font-mono text-xs text-fd-muted-foreground tabular-nums">
                {i + 1}
              </span>
              <span className="mt-0.5 [&_svg]:size-[18px]">
                <SectionIcon name={s.icon} />
              </span>
              <span className="min-w-0 flex-1">
                <span className="block font-medium">{lang === 'ja' ? s.ja : s.en}</span>
                <span className="mt-0.5 block text-sm text-fd-muted-foreground">{BLURB[key][lang]}</span>
              </span>
              <ArrowRight className="mt-1 size-4 shrink-0 text-fd-muted-foreground transition-transform duration-200 group-hover:translate-x-0.5 group-hover:text-fd-foreground" />
            </Link>
          </StaggerItem>
        );
      })}
    </Stagger>
  );
}
