import type { RawDict } from "../en";

/** 日本語: thread — チャットのメッセージ（エージェントページとサイドパネル）とチャットのサイドパネル（R82）。 */
export default {
  label: "メッセージ",
  loading: "メッセージを読み込み中…",
  loadFailed: "メッセージを読み込めませんでした。",
  thinking: "エージェントが考えています",
  openRun: "実行を開く",
  jump: "最新へ移動",
  attachments: "添付ファイル",
  approval: {
    title: "承認が必要です",
    tool: (tool: string) => `ツール: ${tool}`,
    waiting: "メンバーの応答を待っています。",
    announce: (what: string) => `承認が必要です: ${what}`,
  },
  panel: {
    label: "エージェントとのチャット",
    pick: (title: string) => `チャットを切り替え: ${title}`,
    newChat: "新しいチャット",
    pinned: "ピン留め",
    recent: "最近のチャット",
    openPage: "エージェントページで開く",
    close: "チャットを閉じる",
    empty: "仕事についてエージェントに聞いてみましょう。",
    emptyIssue: (identifier: string) => `${identifier} についてエージェントに聞いてみましょう。`,
  },
} satisfies RawDict["thread"];
