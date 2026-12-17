/*
 * Card – ported from affectUI "Card" (clean style).
 * Source: https://www.affectui.com/components/card
 *         https://github.com/flohoeller/affectui/blob/main/components/card-clean.tsx
 * Copyright (c) 2026 Florian Höller (adfects). MIT License – see ../LICENSE.
 * Rewritten for SolidJS + Tailwind in DoubleA.
 */
import { Show, children, createContext, splitProps, useContext, type JSX } from "solid-js";
import { Dynamic } from "solid-js/web";
import { cn } from "~/lib/utils";
import { MUTED, SURFACE, SURFACE_HOVER } from "../tones";

type CardElement = "div" | "section" | "article" | "li";
const ELEMENTS: readonly string[] = ["div", "section", "article", "li"];
const TITLE_TAGS: readonly string[] = ["h2", "h3", "h4", "p"];

export type CardProps = JSX.HTMLAttributes<HTMLElement> & {
  /** The element it renders as – section or article for a landmark-like card, li inside a list of cards */
  as?: CardElement;
  /**
   * The whole card is a click target: it lifts on hover, and a link or button in CardHeader's title
   * covers the card – other buttons inside stay clickable on their own
   */
  interactive?: boolean;
  /** Shown as picked: a gray fill and a firmer edge. Put aria-pressed or aria-current on the title's button or link */
  selected?: boolean;
};

const CardContext = createContext<{ interactive: () => boolean }>({ interactive: () => false });

/** In an interactive card, other controls sit above the stretched title link */
const LIFT_CONTROLS =
  "[&_:is(a,button,input,select,textarea,label,summary,[tabindex]):not([data-slot=card-title]_*)]:relative [&_:is(a,button,input,select,textarea,label,summary,[tabindex]):not([data-slot=card-title]_*)]:z-[1]";

/** The title's link or button reads like the title and stretches over the card; its ring goes around the card */
const TITLE_LINK =
  "[&_:is(a,button)]:cursor-pointer [&_:is(a,button)]:text-start [&_:is(a,button)]:no-underline [&_:is(a,button)]:outline-none [&_:is(a,button)]:after:absolute [&_:is(a,button)]:after:inset-0 [&_:is(a,button)]:after:z-0 [&_:is(a,button)]:after:rounded-[10px] [&_:is(a,button)]:focus-visible:after:outline-2 [&_:is(a,button)]:focus-visible:after:outline-offset-2 [&_:is(a,button)]:focus-visible:after:outline-[#0060e2b3] dark:[&_:is(a,button)]:focus-visible:after:outline-[#4d8dffcc]";

/** A gray fill and a firmer edge – no colored ring */
const SELECTED =
  "bg-[color-mix(in_srgb,var(--card-foreground)_3.5%,var(--card))] shadow-[0_0_0_0.5px_rgba(0,0,0,0.14),0_1px_2px_0_rgba(0,0,0,0.05)] dark:bg-[color-mix(in_srgb,var(--card-foreground)_6%,var(--card))] dark:shadow-[0_0_0_0.5px_rgba(255,255,255,0.2),0_1px_2px_rgba(0,0,0,0.4)] forced-colors:border-2 forced-colors:border-[Highlight]";

/** The white card every screen is built from: a 0.5px hairline, a soft drop, a header, content and a footer */
export function Card(props: CardProps) {
  const [l, rest] = splitProps(props, ["as", "interactive", "selected", "class", "children"]);
  const tag = () => (l.as && ELEMENTS.includes(l.as) ? l.as : "div");
  return (
    <CardContext.Provider value={{ interactive: () => !!l.interactive }}>
      <Dynamic
        component={tag()}
        data-interactive={l.interactive ? "" : undefined}
        data-selected={l.selected ? "" : undefined}
        class={cn(
          "relative m-0 flex min-w-0 list-none flex-col gap-3 p-4 text-start text-[13px] leading-5 antialiased",
          "transition-[box-shadow,background-color] duration-150 motion-reduce:transition-none",
          "forced-colors:border forced-colors:border-[CanvasText]",
          SURFACE,
          l.interactive && cn("cursor-pointer", LIFT_CONTROLS, !l.selected && SURFACE_HOVER),
          l.selected && SELECTED,
          l.class,
        )}
        {...rest}
      >
        {l.children}
      </Dynamic>
    </CardContext.Provider>
  );
}

export type CardHeaderProps = Omit<JSX.HTMLAttributes<HTMLDivElement>, "title"> & {
  /** The title – text, or a link / button that makes the whole card clickable when the Card is interactive */
  title?: JSX.Element;
  /** A quiet line or two under the title */
  description?: JSX.Element;
  /** Something small at the start, e.g. an icon */
  icon?: JSX.Element;
  /** Something at the end of the title line: an icon button, a menu, a badge */
  action?: JSX.Element;
  /** The title's element – h3 by default; pick the level that fits the page's outline */
  titleAs?: "h2" | "h3" | "h4" | "p";
};

/** Text or an element – not null, false or an empty string */
const has = (n: unknown) => n != null && n !== false && n !== "";

export function CardHeader(props: CardHeaderProps) {
  const [l, rest] = splitProps(props, [
    "title",
    "description",
    "icon",
    "action",
    "titleAs",
    "class",
    "children",
  ]);
  const card = useContext(CardContext);
  const title = children(() => l.title);
  const description = children(() => l.description);
  const icon = children(() => l.icon);
  const action = children(() => l.action);
  const titleTag = () => (l.titleAs && TITLE_TAGS.includes(l.titleAs) ? l.titleAs : "h3");
  return (
    <div class={cn("flex min-w-0 items-start gap-3", l.class)} {...rest}>
      <Show when={has(icon())}>
        <span class={cn("flex min-h-5 min-w-5 flex-none items-center justify-center [&>svg]:size-4", MUTED)}>
          {icon()}
        </span>
      </Show>
      <div class="grid min-w-0 flex-1 gap-0.5">
        <Show when={has(title())}>
          <Dynamic
            component={titleTag()}
            data-slot="card-title"
            class={cn(
              "m-0 text-[13px] leading-5 font-medium tracking-normal wrap-anywhere text-foreground",
              card.interactive() && TITLE_LINK,
            )}
          >
            {title()}
          </Dynamic>
        </Show>
        <Show when={has(description())}>
          <p class={cn("m-0 text-[13px] leading-5 wrap-anywhere", MUTED)}>{description()}</p>
        </Show>
        {l.children}
      </div>
      <Show when={has(action())}>
        <div class="flex h-5 flex-none items-center gap-1">{action()}</div>
      </Show>
    </div>
  );
}

export type CardContentProps = JSX.HTMLAttributes<HTMLDivElement>;

export function CardContent(props: CardContentProps) {
  const [l, rest] = splitProps(props, ["class"]);
  return <div class={cn("min-w-0 wrap-anywhere", l.class)} {...rest} />;
}

export type CardFooterProps = JSX.HTMLAttributes<HTMLDivElement>;

/** A row at the bottom: a status or meta at the start, buttons at the end (give the first button `ms-auto`) */
export function CardFooter(props: CardFooterProps) {
  const [l, rest] = splitProps(props, ["class"]);
  return (
    <div
      class={cn("flex min-h-7 min-w-0 flex-wrap items-center gap-2 text-xs leading-4", MUTED, l.class)}
      {...rest}
    />
  );
}
