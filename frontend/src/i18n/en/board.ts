/** English: board (R85). Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  kanban: "Board",
  list: "Issues by status",
  column: (status: string, n: number) => `${status}, ${n} ${n === 1 ? "issue" : "issues"}`,
  newIn: (status: string) => `New issue in ${status}`,
  dragHint:
    "Drag a card to another status or place. With the keyboard, change the status from the card's status menu.",
  readOnlyHint: "Read only: cards cannot be moved.",
  moreLabels: (n: number) => `+${n}`,
  moreLabelsSr: (names: string) => `Also labeled ${names}`,
  estimate: (v: string) => `Estimate: ${v}`,
  due: (date: string) => `Due ${date}`,
  overdue: (date: string) => `Overdue, was due ${date}`,
  tasks: (done: number, total: number) => `${done} of ${total} tasks done`,
};
