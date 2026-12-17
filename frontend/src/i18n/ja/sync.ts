import type { RawDict } from "../en";

/** 日本語: sync — リアルタイム接続の状態と、変更を保存するときのトースト。キーは en/sync.ts と同じ。 */
export default {
  status: {
    live: "ライブ",
    connecting: "接続中…",
    offline: "オフライン",
    over: (transport: string) => `${transport} でリアルタイム同期`,
    fallback: "WebSocket に接続できないため、このセッションでは SSE を使用しています。",
  },
  error: {
    network: "DoubleA に接続できません。ネットワークを確認してください。",
    offline: "オフラインです。オンラインに戻ってから、もう一度お試しください。",
    server: "DoubleA で問題が発生しました。もう一度お試しください。",
    session: "セッションが終了しました。もう一度サインインしてください。",
    forbidden: "この操作を行う権限がありません。",
    notFound: "見つかりません。削除された可能性があります。",
    unknown: "問題が発生しました。",
  },
  failed: {
    issueUpdate: "課題を更新できませんでした",
    issueCreate: "課題を作成できませんでした",
    issueDelete: "課題を削除できませんでした",
    taskCreate: "タスクを追加できませんでした",
    taskUpdate: "タスクを更新できませんでした",
    comment: "コメントを投稿できませんでした",
    markRead: "既読にできませんでした",
    runStart: "実行を開始できませんでした",
    runAction: "実行への操作が受け付けられませんでした",
    runOpen: "実行を開けませんでした",
    agentDisable: "エージェントを無効にできませんでした",
    proposal: "提案への判断を保存できませんでした",
    openaiRemove: "OpenAI との接続を削除できませんでした",
    githubRemove: "GitHub App を削除できませんでした",
    modelsSave: "モデルを保存できませんでした",
    modelsRefresh: "モデル一覧を更新できませんでした",
    repoSync: (name: string) => `${name} を同期できませんでした`,
    repoRemove: (name: string) => `${name} を削除できませんでした`,
  },
  done: {
    issueCreated: (identifier: string) => `${identifier} を作成しました`,
    agentDisabled: "エージェントを無効にしました",
    agentSaved: (name: string) => `${name} を保存しました`,
    agentCreated: "エージェントを作成しました",
    proposalRejected: "提案を却下しました",
  },
} satisfies RawDict["sync"];
