/*
 * Breadcrumb parts – ported from affectUI "Breadcrumb" (clean style).
 * Source: https://www.affectui.com/components/breadcrumb
 *         https://github.com/flohoeller/affectui/blob/main/components/breadcrumb-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { DropdownMenu } from "@kobalte/core/dropdown-menu";
import { CornerDownRight, Ellipsis } from "lucide-solid";
import { createSignal, For, Match, Show, Switch, type JSX } from "solid-js";
import { cn } from "~/lib/utils";
import { POPOVER } from "../tones";

export type BreadcrumbItem = {
  label: string;
  /** Makes the crumb a link */
  href?: string;
  /** Makes the crumb a button when there is no href – or runs before a link navigates (e.g. a router's navigate).
   *  From the … menu it gets no event when picked by keyboard. */
  onClick?: (event?: MouseEvent) => void;
  /** A 14px glyph before the label, e.g. a lucide-solid icon */
  icon?: JSX.Element;
};

/** The full name as a tooltip – only while it is cut short */
const fullTitle = (label: string) => (e: PointerEvent) => {
  const el = e.currentTarget as HTMLElement;
  const text = el.querySelector<HTMLElement>("[data-label]");
  if (text && text.scrollWidth > text.clientWidth + 1) el.title = label;
  else el.removeAttribute("title");
};

const LINK =
  "inline-flex max-w-full min-w-0 items-center gap-1.5 rounded-[4px] text-inherit no-underline [-webkit-tap-highlight-color:transparent]";
const RING =
  "outline-none focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-[#0060e2b3]";
const HOVER =
  "cursor-pointer transition-colors duration-[120ms] hover:text-black/88 dark:hover:text-white/90";

/** One crumb: the current page in ink, a link, a button, or plain text */
export function Crumb(props: { item: BreadcrumbItem; current: boolean }) {
  const inner = () => (
    <>
      <Show when={props.item.icon}>
        <span aria-hidden="true" class="grid size-3.5 shrink-0 place-items-center [&_svg]:size-3.5">
          {props.item.icon}
        </span>
      </Show>
      <span data-label="" dir="auto" class={cn("min-w-0 truncate", !props.current && "max-w-[200px]")}>
        {props.item.label}
      </span>
    </>
  );
  const enter = (e: PointerEvent) => fullTitle(props.item.label)(e);
  return (
    <Switch
      fallback={
        <span class={cn(LINK, "cursor-default")} onPointerEnter={enter}>
          {inner()}
        </span>
      }
    >
      <Match when={props.current}>
        <span
          aria-current="page"
          onPointerEnter={enter}
          class={cn(
            LINK,
            "cursor-default font-medium text-black/88 dark:text-white/90",
            "animate-in duration-[260ms] fade-in-0 slide-in-from-left-1 motion-reduce:animate-none",
          )}
        >
          {inner()}
        </span>
      </Match>
      <Match when={props.item.href}>
        <a
          href={props.item.href}
          onClick={(e) => props.item.onClick?.(e)}
          onPointerEnter={enter}
          class={cn(LINK, HOVER, RING)}
        >
          {inner()}
        </a>
      </Match>
      <Match when={props.item.onClick}>
        <button
          type="button"
          onClick={(e) => props.item.onClick?.(e)}
          onPointerEnter={enter}
          class={cn(LINK, HOVER, RING, "border-0 bg-transparent p-0 font-[inherit]")}
        >
          {inner()}
        </button>
      </Match>
    </Switch>
  );
}

const ROW = cn(
  "flex min-h-8 min-w-0 cursor-pointer items-center gap-[9px] rounded-[8px] pr-2.5 text-start whitespace-nowrap text-black/60 no-underline outline-none select-none dark:text-white/62",
  "transition-colors duration-[120ms] data-[highlighted]:bg-black/[0.035] data-[highlighted]:text-black/88",
  "data-[disabled]:cursor-default dark:data-[highlighted]:bg-white/6 dark:data-[highlighted]:text-white/90",
  "pointer-coarse:min-h-10",
);

/** The folded crumbs: a … button that opens them as a menu, each one a step deeper */
export function BreadcrumbMore(props: { items: BreadcrumbItem[] }) {
  const [open, setOpen] = createSignal(false);
  const n = () => props.items.length;
  const body = (item: BreadcrumbItem) => (
    <>
      <span
        aria-hidden="true"
        class="grid size-4 shrink-0 place-items-center text-black/45 dark:text-white/45"
      >
        <Show when={item.icon} fallback={<CornerDownRight class="size-[15px]" stroke-width={1.5} />}>
          <span class="[&_svg]:size-[15px]">{item.icon}</span>
        </Show>
      </span>
      <span dir="auto" class="min-w-0 truncate">
        {item.label}
      </span>
    </>
  );
  return (
    <DropdownMenu open={open()} onOpenChange={setOpen} gutter={6} placement="bottom-start">
      <DropdownMenu.Trigger
        aria-label={n() === 1 ? "Show 1 more crumb" : `Show ${n()} more crumbs`}
        title={props.items.map((i) => i.label).join(" / ")}
        class={cn(
          "relative grid h-5 w-6 shrink-0 cursor-pointer place-items-center rounded-[4px] border-0 bg-transparent p-0 text-black/45 dark:text-white/45",
          "transition-colors duration-[120ms] hover:bg-black/4 hover:text-black/88 aria-expanded:bg-black/4 aria-expanded:text-black/88",
          "dark:hover:bg-white/6 dark:hover:text-white/90 dark:aria-expanded:bg-white/6 dark:aria-expanded:text-white/90",
          RING,
        )}
      >
        <Ellipsis class="size-4" stroke-width={1.5} />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          aria-label="More crumbs"
          class={cn(
            POPOVER,
            "z-50 grid max-h-[calc(100vh-16px)] max-w-[min(320px,calc(100vw-16px))] min-w-[168px] gap-px overflow-y-auto overscroll-contain p-1 text-[13px] leading-5 outline-none",
            "origin-(--kb-menu-content-transform-origin) animate-in duration-200 fade-in-0 zoom-in-95 motion-reduce:animate-none",
          )}
        >
          <For each={props.items}>
            {(item, i) => {
              const style = { "padding-left": `${10 + Math.min(i(), 3) * 12}px` };
              return (
                <Switch
                  fallback={
                    <DropdownMenu.Item
                      class={ROW}
                      style={style}
                      title={item.label}
                      disabled={!item.onClick}
                      onSelect={() => item.onClick?.()}
                    >
                      {body(item)}
                    </DropdownMenu.Item>
                  }
                >
                  <Match when={item.href}>
                    <DropdownMenu.Item
                      as="a"
                      href={item.href}
                      class={ROW}
                      style={style}
                      title={item.label}
                      closeOnSelect={false}
                      onClick={(e: MouseEvent) => {
                        item.onClick?.(e);
                        setOpen(false);
                      }}
                    >
                      {body(item)}
                    </DropdownMenu.Item>
                  </Match>
                </Switch>
              );
            }}
          </For>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu>
  );
}
