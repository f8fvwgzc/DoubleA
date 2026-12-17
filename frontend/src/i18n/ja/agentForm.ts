import type { RawDict } from "../en";

/** 日本語: agentForm — エージェントの作成・編集ダイアログ。en/agentForm.ts と同じキー（`satisfies` で検査）。 */
export default {
  dialog: {
    newTitle: "新しいエージェント",
    editTitle: (name: string) => `${name} を編集`,
    desc: "エージェントはワークスペースのメンバーです。参加するチームで何ができるかは Cedar が判断します。",
    submit: "エージェントを作成",
  },
  fields: {
    name: "名前",
    key: "キー",
    keyHint: "英小文字とハイフンを使います。保存後は変更できません。",
    description: "説明",
    harness: "ハーネス",
    harnessHint: "使えるツール、制限、サンドボックスを決めます。",
    teams: "チーム",
    skills: "スキル",
  },
  harness: {
    chat: "チャット: 質問への回答、課題の閲覧",
    plan: "計画: タスクの提案",
    code: "コード: サンドボックスで作業",
  },
  teams: {
    notOwner: "このチームのオーナーではありません",
    emptyAdmin: "チームはまだありません。エージェントはどのチームにも参加しません。",
    emptyOwner: "オーナーになっているチームがありません。ワークスペース管理者に依頼してください。",
  },
  profile: {
    title: "プロフィール（任意）",
    hint: "空欄のままにすると、説明が役割として使われます。リストは 1 行に 1 項目ずつ入力してください。",
    role: "役割",
    goals: "目標",
    do: "すること",
    dont: "しないこと",
    output_format: "出力形式",
  },
  enhance: {
    button: "AI で改善",
    running: "改善中…",
    tooShort: "先にエージェントの説明を簡単に入力してください。",
    filled: "AI の提案を反映しました。保存する前に内容を確認してください。",
    diff: "プロンプトの変更を表示",
  },
  errors: {
    keyTaken: "このキーは別のエージェントが使用しています。別のキーを入力してください。",
    noTeam:
      "自分がオーナーのチームを選択してください。チームに属さないエージェントを保存できるのはワークスペース管理者のみです。",
    open: "エージェントを開けませんでした",
  },
  model: {
    label: "モデル",
    effort: "推論レベル",
    default: "ワークスペースの既定",
    off: (id: string) => `${id}（無効）`,
    hint: "OpenClaw Enterprise はこのモデルでこのエージェントを実行します。",
    notEnabled: "このモデルは有効ではなくなりました。別のモデルを選んでください。",
  },
  designer: {
    label: "新しいエージェントの設計を許可",
    hint: "このページで誰かが「依頼する」を使うと、新しいエージェントを設計できます。",
  },
  oce: {
    pending: "保存しました。OpenClaw Enterprise は復旧後に更新されます",
  },
} satisfies RawDict["agentForm"];
