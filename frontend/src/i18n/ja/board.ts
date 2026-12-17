import type { RawDict } from "../en";

/** 日本語: board (R85). Same keys as en/board.ts (checked by `satisfies`). */
export default {
  kanban: "ボード",
  list: "ステータス別の課題",
  column: (status: string, n: number) => `${status}、${n}件`,
  newIn: (status: string) => `${status}に課題を作成`,
  dragHint:
    "カードをドラッグすると、ステータスや並び順を変更できます。キーボードでは、カードのステータスメニューから変更できます。",
  readOnlyHint: "閲覧のみのため、カードは移動できません。",
  moreLabels: (n: number) => `+${n}`,
  moreLabelsSr: (names: string) => `ほかのラベル: ${names}`,
  estimate: (v: string) => `見積もり: ${v}`,
  due: (date: string) => `期限 ${date}`,
  overdue: (date: string) => `期限切れ（${date}）`,
  tasks: (done: number, total: number) => `タスク ${total}件中 ${done}件完了`,
} satisfies RawDict["board"];
