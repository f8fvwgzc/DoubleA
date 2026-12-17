import type { RawDict } from "../en";

/** 日本語: console. Same keys as en/console.ts (checked by `satisfies`). */
export default {
  workspaces: "ワークスペース",
  users: "ユーザー",
  required: "入力してください。",
  ws: {
    name: "名前",
    namePlaceholder: "ワークスペース名",
    slug: "スラッグ",
    slugInvalid: "英小文字・数字・ハイフンで 2〜79 文字にしてください。",
    adminEmail: "ワークスペース管理者のメールアドレス（任意）",
    create: "ワークスペースを作成",
    created: "作成日",
    done: (name: string) => `ワークスペース「${name}」を作成しました`,
    empty: "ワークスペースはまだありません。",
  },
  user: {
    email: "メールアドレス",
    name: "名前",
    password: "初期パスワード",
    platformAdmin: "プラットフォーム管理者",
    create: "ユーザーを作成",
    done: (email: string) => `ユーザー ${email} を作成しました`,
    agent: "エージェント",
    disabled: "無効",
    empty: "ユーザーはまだいません。",
  },
} satisfies RawDict["console"];
