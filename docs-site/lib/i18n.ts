import { defineI18n } from 'fumadocs-core/i18n';
import { defineI18nUI } from 'fumadocs-ui/i18n';

// English is the source; every page has a Japanese twin `name.ja.mdx`. Pages without one fall back to English.
// URLs always carry the locale (/en/docs/…, /ja/docs/…): a static export has no middleware to rewrite them.
export const i18n = defineI18n({
  defaultLanguage: 'en',
  languages: ['en', 'ja'],
  hideLocale: 'never',
  parser: 'dot',
});

export type Lang = (typeof i18n.languages)[number];

export const i18nUI = defineI18nUI(i18n, {
  en: { displayName: 'English' },
  ja: {
    displayName: '日本語',
    'Search(search trigger)': '検索',
    'Search(search dialog)': '検索',
    'No results found(search dialog)': '結果がありません',
    'On this page(table of contents)': 'このページの内容',
    'No Headings(table of contents)': '見出しなし',
    'Next Page(pagination)': '次のページ',
    'Previous Page(pagination)': '前のページ',
    'Last updated on(page footer)': '最終更新',
    'Choose a language(language switcher)': '言語を選択',
    'Language(language switcher)': '言語',
    'Theme(site menu)': 'テーマ',
    'Toggle Theme(theme switcher)(aria-label)': 'テーマを切り替え',
    'Light(theme switcher)(aria-label)': 'ライト',
    'Dark(theme switcher)(aria-label)': 'ダーク',
    'System(theme switcher)(aria-label)': 'システム',
    'Copy Text(code block)(aria-label)': 'コピー',
    'Copied Text(code block)(aria-label)': 'コピーしました',
    'Open Sidebar(sidebar)(aria-label)': 'サイドバーを開く',
    'Close Sidebar(sidebar)(aria-label)': 'サイドバーを閉じる',
    'Collapse Sidebar(sidebar)(aria-label)': 'サイドバーをたたむ',
    'Skip to Content(skip link)': '本文へ移動',
    'Page Not Found(404 not found page)': 'ページが見つかりません',
    'Back to Home(404 not found page)': 'ホームへ戻る',
    'Table of Contents(inline table of contents)': '目次',
    'Type(type table)': '型',
    'Default(type table)': '既定値',
  },
});

/** Short UI strings of our own components. */
export const t = {
  en: {
    tagline:
      'How DoubleA works, step by step: services, APIs, auth, data, agents, knowledge and the math behind them.',
    start: 'Start with the architecture',
    api: 'Open the API reference',
    sources: 'Source of truth',
    status: 'Status',
  },
  ja: {
    tagline:
      'DoubleA の仕組みを一歩ずつ。サービス、API、認可、データ、エージェント、ナレッジ、そしてその裏にある数学。',
    start: 'アーキテクチャから読む',
    api: 'API リファレンスを開く',
    sources: '根拠となるファイル',
    status: '状態',
  },
} satisfies Record<Lang, Record<string, string>>;
