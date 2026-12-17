import type { RawDict } from "../en";

/** 日本語: voice — 音声メモ（サーバーで文字起こし）とエージェントとのライブ音声（R82）。en/voice.ts と同じキー。 */
export default {
  mic: {
    start: "音声メモを録音",
    stop: "録音を止めて文字起こし",
    recording: "音声メモを録音中",
    transcribing: "文字起こし中…",
  },
  live: {
    start: "エージェントと音声で話す",
    stop: "ライブ音声を終了",
    state: {
      connecting: "接続中…",
      listening: "聞き取り中",
      working: "エージェントが作業中…",
      speaking: "話しています",
    },
  },
  errors: {
    noteFailed: "音声メモに失敗しました",
    liveFailed: "ライブ音声でエラーが発生しました",
    permission: "音声を使うには、ブラウザでマイクへのアクセスを許可してください。",
    noMic: "マイクが見つかりません。",
    micBusy: "マイクを開始できませんでした。",
    unsupported: "このブラウザでは音声を使えません。",
    unavailable: "音声機能にはサーバーの更新が必要です",
    chatGone: "このチャットは削除されました。",
    agentGone: "このチャットのエージェントはもう存在しません。別のエージェントを選んでください。",
    noAgent: "ライブ音声にはエージェントが必要です。先にエージェントを選んでください。",
    connect: "ライブ音声のために OpenAI に接続できませんでした。",
    dropped: "ライブ音声の接続が切れました。",
    live: "ライブ音声で問題が発生しました。",
    openSettings: "組織の設定",
  },
} satisfies RawDict["voice"];
