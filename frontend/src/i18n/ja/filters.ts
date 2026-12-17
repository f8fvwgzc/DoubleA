import type { RawDict } from "../en";

/** 日本語: filters (R85). Same keys as en/filters.ts (checked by `satisfies`). */
export default {
  filter: "フィルター",
  hint: "フィルター (F)",
  menuLabel: "絞り込む項目",
  bar: "フィルター",
  search: "テキストで絞り込み",
  searchLabel: "ID、タイトル、説明で課題を絞り込む",
  clear: "クリア",
  clearLabel: "すべてのフィルターをクリア",
  field: {
    status: "ステータス",
    priority: "優先度",
    assignee: "担当者",
    labels: "ラベル",
    milestone: "マイルストーン",
    iteration: "イテレーション",
  },
  op: {
    is: "が",
    anyOf: "が次のいずれか",
  },
  more: (n: number) => `ほか ${n} 件`,
  sep: "、",
  edit: (field: string, values: string) => `${field}のフィルターを変更: ${values}`,
  remove: (field: string) => `${field}のフィルターを外す`,
  group: (field: string) => `${field}のフィルター`,
  selected: (n: number) => `${n} 件選択中`,
  empty: {
    assignee: "メンバーがいません",
    labels: "ラベルがありません",
    milestone: "このプロジェクトにはマイルストーンがありません",
    iteration: "このチームにはイテレーションがありません",
  },
  unknown: "不明",
  current: "現在",
  agent: "エージェント",
  loadFailed: "選択肢を読み込めませんでした",
} satisfies RawDict["filters"];
