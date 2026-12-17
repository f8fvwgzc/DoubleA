import type { RawDict } from "../en";

/** 日本語: inbox. Same keys as en/inbox.ts (checked by `satisfies`). */
export default {
  unread: (n: number) => `未読 ${n} 件`,
  markAllRead: "すべて既読にする",
  markRead: "既読にする",
  allRead: "すべての通知を既読にしました",
  marked: "既読にしました",
  emptyTitle: "受信トレイは空です",
  emptyHint:
    "すべて確認済みです。担当の割り当て、ステータスの変更、フォロー中の課題へのコメントがここに届きます。",
  unreadDot: "未読",
  assigned: (ref: string) => `${ref} があなたに割り当てられました`,
  moved: (ref: string, status: string) => `${ref} のステータスが「${status}」になりました`,
  commented: (who: string, ref: string) => `${who} さんが ${ref} にコメントしました`,
} satisfies RawDict["inbox"];
