import { Show, type ParentProps } from "solid-js";
import { Dialog } from "@kobalte/core/dialog";
import { t } from "~/i18n";
import { SIDEBAR_ID, useSidebar } from "./sidebar/context";
import { SidebarBody } from "./sidebar/SidebarBody";

const SLIDE = "duration-200 ease-linear motion-reduce:transition-none";

/**
 * shadcn-style app sidebar (15rem). Desktop: a panel that collapses off-canvas (width + slide), state in
 * prefs. Small screens: a modal drawer (focus trap, Escape, backdrop) that closes on navigation.
 */
export function Sidebar(props: { unread: number }) {
  const sb = useSidebar();
  return (
    <Show when={!sb.isMobile()} fallback={<MobileSidebar unread={props.unread} />}>
      <div
        id={SIDEBAR_ID}
        data-state={sb.open() ? "expanded" : "collapsed"}
        inert={!sb.open() || undefined}
        class={`shrink-0 overflow-hidden transition-[width] ${SLIDE}`}
        classList={{ "w-60": sb.open(), "w-0": !sb.open() }}
      >
        <div
          class={`h-full w-60 transition-transform ${SLIDE}`}
          classList={{ "-translate-x-full": !sb.open() }}
        >
          <SidebarBody unread={props.unread} />
        </div>
      </div>
    </Show>
  );
}

function MobileSidebar(props: { unread: number }) {
  const sb = useSidebar();
  // No Dialog.Trigger, so Kobalte has nowhere to return focus: use the header trigger, unless focus
  // already moved on (e.g. into the new-issue dialog opened from the drawer).
  const refocus = () => {
    const a = document.activeElement;
    if (!a || a === document.body) sb.trigger()?.focus({ preventScroll: true });
  };
  return (
    <Dialog open={sb.openMobile()} onOpenChange={sb.setOpenMobile}>
      <Dialog.Portal>
        <Dialog.Overlay class="fixed inset-0 z-50 bg-black/50 data-[closed]:animate-out data-[closed]:fade-out-0 data-[expanded]:animate-in data-[expanded]:fade-in-0 motion-reduce:animate-none" />
        <Dialog.Content
          id={SIDEBAR_ID}
          onCloseAutoFocus={refocus}
          class="fixed inset-y-0 left-0 z-50 w-60 border-r border-sidebar-border shadow-lg outline-none data-[closed]:animate-out data-[closed]:slide-out-to-left data-[expanded]:animate-in data-[expanded]:slide-in-from-left motion-reduce:animate-none"
        >
          <Dialog.Title class="sr-only">{t("shell.sidebar")}</Dialog.Title>
          <SidebarBody unread={props.unread} />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog>
  );
}

/** The page frame next to the sidebar: an inset rounded card on desktop, full-bleed on small screens. */
export function SidebarInset(props: ParentProps) {
  const sb = useSidebar();
  return (
    <div
      class={`flex min-w-0 flex-1 overflow-hidden bg-background transition-[margin] md:my-2 md:mr-2 md:rounded-xl md:border md:shadow-xs ${SLIDE}`}
      classList={{ "md:ml-2": !sb.open() }}
    >
      {props.children}
    </div>
  );
}
