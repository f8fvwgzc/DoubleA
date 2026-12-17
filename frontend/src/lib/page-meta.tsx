import {
  createContext,
  createEffect,
  createMemo,
  createSignal,
  onCleanup,
  useContext,
  type Accessor,
  type ParentProps,
} from "solid-js";

export type Crumb = { label: string; href?: string };
export type PageMeta = { title: string; crumbs: Crumb[] };

const BRAND = "DoubleA";
const EMPTY: PageMeta = { title: BRAND, crumbs: [] };

type MetaCtx = {
  meta: Accessor<PageMeta>;
  /** Adds a screen's meta on top; returns its removal. The top-most mounted one wins. */
  push: (m: Accessor<PageMeta>) => () => void;
  setUnread: (n: Accessor<number> | undefined) => void;
};
const Ctx = createContext<MetaCtx>();

/** "(3) ENG-12 Fix login · Engineering › Web app · DoubleA". The number is unread inbox items. */
export function formatTitle(m: PageMeta, unread = 0): string {
  const trail = m.crumbs.map((c) => c.label).join(" › ");
  const text = [m.title === BRAND ? "" : m.title, trail, BRAND].filter(Boolean).join(" · ");
  return unread > 0 ? `(${unread}) ${text}` : text;
}

/**
 * Breadcrumbs for the header and the browser tab title (R17, R62), for every screen: mounted once in
 * Root, above login, console and the app shell. Callers pass t() text, so the title follows the language.
 * A nested provider (older pages wrap themselves) just uses the outer one.
 */
export function PageMetaProvider(props: ParentProps<{ unread?: Accessor<number> }>) {
  const parent = useContext(Ctx);
  if (parent) {
    if (props.unread) useUnreadCount(props.unread);
    return <>{props.children}</>;
  }
  const [stack, setStack] = createSignal<Accessor<PageMeta>[]>([]);
  const [unread, setUnread] = createSignal<Accessor<number>>();
  const meta = createMemo(() => stack().at(-1)?.() ?? EMPTY);
  createEffect(() => {
    document.title = formatTitle(meta(), unread()?.() ?? 0);
  });
  const value: MetaCtx = {
    meta,
    push: (m) => {
      setStack((s) => [...s, m]);
      return () => setStack((s) => s.filter((x) => x !== m));
    },
    setUnread: (n) => setUnread(() => n),
  };
  if (props.unread) value.setUnread(props.unread);
  return <Ctx.Provider value={value}>{props.children}</Ctx.Provider>;
}

/**
 * Call in a page: usePageMeta(() => ({ title: t("routes.inbox"), crumbs: [] })). Reactive. A page that
 * replaces another (or a screen inside a fallback title) simply stacks on top until it unmounts.
 */
export function usePageMeta(fn: () => PageMeta) {
  const ctx = useContext(Ctx);
  if (!ctx) return;
  const m = createMemo(fn);
  onCleanup(ctx.push(m));
}

/** The app shell supplies the unread inbox count shown as "(n)" in the tab title. */
export function useUnreadCount(n: Accessor<number>) {
  const ctx = useContext(Ctx);
  if (!ctx) return;
  ctx.setUnread(n);
  onCleanup(() => ctx.setUnread(undefined));
}

export function useCrumbs(): Accessor<PageMeta> {
  return useContext(Ctx)?.meta ?? (() => ({ title: "", crumbs: [] }));
}
