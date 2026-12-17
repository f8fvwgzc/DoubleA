import type { RawDict } from "../en";

/** 日本語: project (R85). Same keys as en/project.ts (checked by `satisfies`). */
export default {
  tabs: {
    label: "プロジェクトのセクション",
    overview: "概要",
    work: "作業ボード",
    calendar: "カレンダー",
    reports: "レポート",
    retrospective: "振り返り",
    openCount: (n: number) => `未完了の課題 ${n} 件`,
  },
  layout: {
    notFoundHint: "削除されたか、リンクが間違っている可能性があります。",
    allProjects: "すべてのプロジェクト",
    loadFailed: "このプロジェクトの課題を読み込めませんでした",
  },
  overview: {
    status: "ステータス",
    none: "なし",
    start: "開始日",
    description: "説明",
    noDescription: "説明はまだありません。",
    byStatus: "ステータス別の課題",
    total: (n: number) => `課題 ${n} 件`,
    openBoard: "作業ボードを開く",
    noMilestones: "マイルストーンはまだありません。",
    milestoneDone: (done: number, total: number) => `${total} 件中 ${done} 件完了`,
  },
  work: {
    viewNotFound: "ビューが見つかりません",
    viewNotFoundHint: "削除されたか、別のプロジェクトのビューです。",
    backToAll: "すべての課題に戻る",
    viewLoadFailed: "ビューを読み込めませんでした",
    viewOffline: "オフラインです",
    viewOfflineHint: "オンラインに戻ると、このビューが開きます。",
    noMatch: "条件に一致する課題はありません",
    noMatchView: "このビューに一致する課題はありません",
    noMatchHint: "フィルターを変更すると、ほかの課題が表示されます。",
    clearFilters: "フィルターをクリア",
    empty: "このプロジェクトにはまだ課題がありません",
    emptyHint: "新しい課題はバックログから始まります。C キーで作成できます。",
    newIssue: "新規課題",
  },
} satisfies RawDict["project"];
