// One hue per section: sidebar icon, title eyebrow, diagrams. Everything else stays neutral.
// Light/dark pairs are tuned for ≥ 4.5:1 text contrast on the page background.
export type SectionKey =
  'overview' | 'api' | 'auth' | 'data' | 'config' | 'agents' | 'knowledge' | 'reliability' | 'math';

export interface Section {
  icon: string; // lucide-react icon name, also used in meta.json
  light: string;
  dark: string;
  en: string;
  ja: string;
}

export const SECTIONS: Record<SectionKey, Section> = {
  overview: { icon: 'Network', light: '#2563eb', dark: '#7aa7ff', en: 'Overview', ja: '概要' },
  api: { icon: 'Braces', light: '#0f8a7e', dark: '#4fd1c1', en: 'API', ja: 'API' },
  auth: { icon: 'ShieldCheck', light: '#b45309', dark: '#f5b453', en: 'Auth and Cedar', ja: '認証と Cedar' },
  data: { icon: 'Database', light: '#15803d', dark: '#6ad38f', en: 'Data', ja: 'データ' },
  config: { icon: 'SlidersHorizontal', light: '#475569', dark: '#a5b4c8', en: 'Configuration', ja: '設定' },
  agents: { icon: 'Bot', light: '#be185d', dark: '#f48fc0', en: 'Agents', ja: 'エージェント' },
  knowledge: { icon: 'Waypoints', light: '#7c3aed', dark: '#b79bff', en: 'Knowledge', ja: 'ナレッジ' },
  reliability: { icon: 'Activity', light: '#c2410c', dark: '#ff9d66', en: 'Reliability', ja: '信頼性' },
  math: { icon: 'Sigma', light: '#be123c', dark: '#ff8aa0', en: 'The math', ja: '数学' },
};

export function sectionOf(slugs: string[] | undefined): SectionKey | undefined {
  const first = slugs?.[0];
  return first && first in SECTIONS ? (first as SectionKey) : undefined;
}

export const ICON_COLOR: Record<string, { light: string; dark: string }> = Object.fromEntries(
  Object.values(SECTIONS).map((s) => [s.icon, { light: s.light, dark: s.dark }]),
);
