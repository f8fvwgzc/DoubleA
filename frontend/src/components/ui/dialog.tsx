import { splitProps, type JSX, type ParentProps } from "solid-js";
import { Dialog as D } from "@kobalte/core/dialog";
import { X } from "lucide-solid";
import { cn } from "~/lib/utils";

export const Dialog = D;
export const DialogTrigger = D.Trigger;

export function DialogContent(props: ParentProps<{ class?: string }>) {
  return (
    <D.Portal>
      <D.Overlay class="fixed inset-0 z-50 bg-black/50 data-[expanded]:animate-in data-[expanded]:fade-in-0" />
      <D.Content
        class={cn(
          "fixed top-1/2 left-1/2 z-50 grid w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-lg border bg-background p-6 shadow-lg sm:max-w-lg data-[expanded]:animate-in data-[expanded]:fade-in-0 data-[expanded]:zoom-in-95",
          props.class,
        )}
      >
        {props.children}
        <D.CloseButton class="absolute top-4 right-4 rounded-xs opacity-70 hover:opacity-100 [&_svg]:size-4">
          <X />
          <span class="sr-only">Close</span>
        </D.CloseButton>
      </D.Content>
    </D.Portal>
  );
}

export function DialogHeader(props: JSX.HTMLAttributes<HTMLDivElement>) {
  const [l, rest] = splitProps(props, ["class"]);
  return <div class={cn("flex flex-col gap-2 text-left", l.class)} {...rest} />;
}
export function DialogFooter(props: JSX.HTMLAttributes<HTMLDivElement>) {
  const [l, rest] = splitProps(props, ["class"]);
  return <div class={cn("flex flex-col-reverse gap-2 sm:flex-row sm:justify-end", l.class)} {...rest} />;
}
export const DialogTitle = (p: ParentProps<{ class?: string }>) => <D.Title class={cn("text-lg leading-none font-semibold", p.class)}>{p.children}</D.Title>;
export const DialogDescription = (p: ParentProps<{ class?: string }>) => <D.Description class={cn("text-sm text-muted-foreground", p.class)}>{p.children}</D.Description>;
