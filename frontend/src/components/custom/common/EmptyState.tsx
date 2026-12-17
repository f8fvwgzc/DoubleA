import type { JSX } from "solid-js";

export function EmptyState(props: {
  icon?: JSX.Element;
  title: string;
  hint?: string;
  action?: JSX.Element;
}) {
  return (
    <div class="flex flex-col items-center justify-center gap-2 py-24 text-center">
      <div class="text-muted-foreground/60 [&_svg]:size-10">{props.icon}</div>
      <p class="font-medium">{props.title}</p>
      {props.hint && <p class="max-w-sm text-sm text-muted-foreground">{props.hint}</p>}
      {props.action}
    </div>
  );
}
