import type { RawDict } from "../en";

/** 日本語: members. Same keys as en/members.ts (checked by `satisfies`). */
export default {
  email: "招待するメールアドレス",
  emailPlaceholder: "name@company.com",
  role: "ロール",
  invite: "招待",
  invited: (email: string) => `${email} を招待しました`,
  agent: "エージェント",
  pageDesc: "このワークスペースにアクセスできるメンバーとエージェントです。",
  inviteTitle: "メンバーを招待",
  inviteDesc: "メールアドレスで追加し、ロールを選びます。",
  listTitle: "ワークスペースのメンバー",
  loadFailed: "メンバーを読み込めませんでした。",
  count: (n: number) => `${n} 人のメンバー`,
  roles: {
    platform_admin: "プラットフォーム管理者",
    workspace_admin: "ワークスペース管理者",
    member: "メンバー",
    guest: "ゲスト",
  },
} satisfies RawDict["members"];
