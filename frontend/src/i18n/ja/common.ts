import type { RawDict } from "../en";

/** 日本語: common. Same keys as en/common.ts (checked by `satisfies`). */
export default {
  save: "保存",
  cancel: "キャンセル",
  delete: "削除",
  create: "作成",
  edit: "編集",
  close: "閉じる",
  confirm: "確認",
  ok: "OK",
  back: "戻る",
  retry: "もう一度試す",
  loading: "読み込み中…",
  saving: "保存中…",
  dismiss: "閉じる",
  notifications: "通知",
  breadcrumb: "パンくずリスト",
  theme: {
    toDark: "ダークテーマに切り替え",
    toLight: "ライトテーマに切り替え",
  },
  language: {
    switch: "英語に切り替え",
  },
  roles: {
    platformAdmin: "プラットフォーム管理者",
    workspaceAdmin: "ワークスペース管理者",
    member: "メンバー",
    guest: "ゲスト",
  },
} satisfies RawDict["common"];
