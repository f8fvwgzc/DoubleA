import { Show } from "solid-js";
import { A } from "@solidjs/router";
import { Check } from "lucide-solid";
import { useMarkRead } from "~/api/mutations/inbox";
import type { Notification } from "~/api/types";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { fmtDateTime, fmtRelative } from "~/i18n/format";
import { useLookup } from "~/lib/lookup";
import { notificationHeadline } from "~/lib/realtime/notify";
import { cn } from "~/lib/utils";
import { toast } from "~/stores/toast";
import { Avatar } from "../common/Avatar";

/** One inbox item. Opening it marks it read (optimistic); so does the check button, without leaving. */
export function NotificationRow(props: { n: Notification; issueRef?: string }) {
  const l = useLookup();
  const read = useMarkRead();
  const unread = () => !props.n.read_at;
  const actor = () => l.user(props.n.actor_user_id)?.name;
  // mutateAsync: the optimistic update replaces this row's object, so <For> remounts the row and
  // mutate() callbacks (tied to this component's observer) would never run. A failure is already
  // toasted by useMarkRead.
  const markRead = () =>
    read.mutateAsync(props.n.id).then(
      () => toast.success(t("inbox.marked")),
      () => undefined,
    );
  return (
    <div
      class={cn(
        "group relative flex items-start gap-3 border-b px-4 py-3 text-sm hover:bg-accent/50",
        unread() && "bg-primary/5",
      )}
    >
      <Avatar name={actor()} size="sm" />
      <div class="flex min-w-0 flex-1 flex-col">
        {/* Stretched link: the whole row opens the issue; the button below sits above it. */}
        <A
          href={props.issueRef ? `/issue/${props.issueRef}` : "/inbox"}
          onClick={() => unread() && read.mutate(props.n.id)}
          class={cn(
            "truncate outline-none after:absolute after:inset-0 focus-visible:underline",
            unread() && "font-medium",
          )}
        >
          {notificationHeadline(props.n, props.issueRef, actor())}
        </A>
        <Show when={props.n.body}>
          <span class="truncate text-muted-foreground">{props.n.body}</span>
        </Show>
      </div>
      <time
        class="shrink-0 text-xs text-muted-foreground"
        datetime={props.n.created_at}
        title={fmtDateTime(props.n.created_at)}
      >
        {fmtRelative(props.n.created_at)}
      </time>
      <Show when={unread()}>
        <span
          class="mt-1.5 size-2 shrink-0 rounded-full bg-primary group-focus-within:hidden group-hover:hidden"
          aria-hidden="true"
        />
        <span class="sr-only">{t("inbox.unreadDot")}</span>
        <Button
          variant="ghost"
          size="icon"
          class="relative z-10 -my-1 hidden size-6 group-focus-within:inline-flex group-hover:inline-flex"
          aria-label={t("inbox.markRead")}
          title={t("inbox.markRead")}
          disabled={read.isPending}
          onClick={markRead}
        >
          <Check />
        </Button>
      </Show>
    </div>
  );
}
