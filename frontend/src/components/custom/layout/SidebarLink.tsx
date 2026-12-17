import { Show, type JSX } from "solid-js";
import { A } from "@solidjs/router";

/** shadcn sidebar row: muted icon, label, optional count. The router marks the active one (aria-current). */
export function SidebarLink(props: {
  href: string;
  icon?: JSX.Element;
  label: string;
  count?: number;
  /** What the count means, for screen readers ("3 unread"); the badge itself is aria-hidden. */
  countLabel?: string;
  end?: boolean;
}) {
  return (
    <A
      href={props.href}
      end={props.end}
      class="flex h-8 items-center gap-2 rounded-md px-2 text-sm outline-none hover:bg-sidebar-accent hover:text-sidebar-foreground focus-visible:ring-2 focus-visible:ring-ring [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-muted-foreground"
      activeClass="bg-sidebar-accent font-medium text-sidebar-foreground"
      inactiveClass="text-sidebar-foreground/80"
    >
      {props.icon}
      <span class="flex-1 truncate">{props.label}</span>
      <Show when={props.count}>
        <span
          aria-hidden={props.countLabel ? "true" : undefined}
          class="min-w-5 rounded-full bg-primary/10 px-1.5 text-center text-xs font-medium text-sidebar-foreground tabular-nums"
        >
          {props.count}
        </span>
        <Show when={props.countLabel}>
          <span class="sr-only">, {props.countLabel}</span>
        </Show>
      </Show>
    </A>
  );
}
