import {
  createContext,
  createEffect,
  createSignal,
  on,
  onCleanup,
  useContext,
  type Accessor,
  type ParentProps,
} from "solid-js";
import { useLocation } from "@solidjs/router";
import { prefs, setSidebar } from "~/stores/prefs";

/** The element the sidebar trigger controls (desktop panel or mobile drawer, whichever is shown). */
export const SIDEBAR_ID = "app-sidebar";
/** Below Tailwind's `md`: the sidebar becomes a modal drawer. */
const MOBILE_QUERY = "(max-width: 767px)";

type SidebarState = {
  /** Desktop: shown, or collapsed off-canvas. Saved in prefs, so it survives reloads and syncs tabs. */
  open: Accessor<boolean>;
  setOpen: (open: boolean) => void;
  /** Small screens: the drawer. Never saved; closes on navigation. */
  openMobile: Accessor<boolean>;
  setOpenMobile: (open: boolean) => void;
  isMobile: Accessor<boolean>;
  /** What the trigger reports as aria-expanded. */
  expanded: Accessor<boolean>;
  toggle: () => void;
  /** The header trigger: focus goes back to it when the drawer closes or the panel hides around it. */
  trigger: Accessor<HTMLElement | undefined>;
  setTrigger: (el: HTMLElement) => void;
};

const Ctx = createContext<SidebarState>();

/** Cmd/Ctrl+B in a field or rich-text editor belongs to it (bold), not to the sidebar. */
const isTyping = (el: EventTarget | null) =>
  el instanceof HTMLElement && (el.isContentEditable || ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName));

const open = () => prefs.sidebar.open;
const setOpen = (v: boolean) => setSidebar("open", v);

/** shadcn-style sidebar state: desktop open (prefs) + mobile drawer, toggled by the trigger or Cmd/Ctrl+B. */
export function SidebarProvider(props: ParentProps) {
  const media = matchMedia(MOBILE_QUERY);
  const [isMobile, setIsMobile] = createSignal(media.matches);
  const onMedia = (e: MediaQueryListEvent) => setIsMobile(e.matches);
  const [openMobile, setOpenMobile] = createSignal(false);
  const [trigger, setTrigger] = createSignal<HTMLElement>();
  const toggle = () => {
    if (isMobile()) return void setOpenMobile((o) => !o);
    // Hiding the panel makes it inert: move focus out first, or it falls to <body>.
    if (open() && document.getElementById(SIDEBAR_ID)?.contains(document.activeElement)) trigger()?.focus();
    setOpen(!open());
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.isComposing || e.altKey || e.shiftKey || !(e.metaKey || e.ctrlKey)) return;
    if (e.key.toLowerCase() !== "b" || isTyping(e.target)) return;
    e.preventDefault();
    toggle();
  };
  media.addEventListener("change", onMedia);
  window.addEventListener("keydown", onKey);
  onCleanup(() => {
    media.removeEventListener("change", onMedia);
    window.removeEventListener("keydown", onKey);
  });
  // The drawer closes when a link is followed and when the window grows past the breakpoint.
  const location = useLocation();
  createEffect(on([() => location.pathname, isMobile], () => setOpenMobile(false), { defer: true }));
  const value: SidebarState = {
    open,
    setOpen,
    openMobile,
    setOpenMobile,
    isMobile,
    expanded: () => (isMobile() ? openMobile() : open()),
    toggle,
    trigger,
    setTrigger,
  };
  return <Ctx.Provider value={value}>{props.children}</Ctx.Provider>;
}

export function useSidebar(): SidebarState {
  const s = useContext(Ctx);
  if (!s) throw new Error("SidebarProvider missing");
  return s;
}
