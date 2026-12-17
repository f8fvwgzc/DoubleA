/** English: inbox. Plain strings, or functions for values with parameters. Keep 1–2 levels deep, no arrays. */
export default {
  unread: (n: number) => `${n} unread`,
  markAllRead: "Mark all read",
  markRead: "Mark as read",
  allRead: "All notifications marked as read",
  marked: "Marked as read",
  emptyTitle: "Inbox zero",
  emptyHint:
    "You're all caught up. Assignments, status changes and comments on issues you follow show up here.",
  unreadDot: "Unread",
  assigned: (ref: string) => `${ref} assigned to you`,
  moved: (ref: string, status: string) => `${ref} moved to ${status}`,
  commented: (who: string, ref: string) => `${who} commented on ${ref}`,
};
