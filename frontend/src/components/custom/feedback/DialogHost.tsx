import { createEffect, onMount, Show } from "solid-js";
import { Button } from "~/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "~/components/ui/dialog";
import { t } from "~/i18n";
import { currentDialog, settle, type DialogRequest } from "~/stores/dialog";

/**
 * The front request of src/stores/dialog.ts as a shadcn dialog: `await confirm({...})` anywhere.
 * Confirm resolves true; Cancel, Escape, the close button and an outside click resolve false.
 */
export function DialogHost() {
  // Kobalte gives focus back to a Dialog.Trigger, and these dialogs have none: once the queue is empty,
  // return it to what had focus when the first one opened (if it is still there and nothing took focus).
  let opener: Element | null | undefined; // undefined: no dialog open
  createEffect(() => {
    const open = currentDialog() !== undefined;
    if (open && opener === undefined) opener = document.activeElement;
    if (open || opener === undefined) return;
    const el = opener;
    opener = undefined;
    // After Kobalte's own close handling (a 0 ms timer queued when the dialog unmounted).
    setTimeout(() => {
      const lost = !document.activeElement || document.activeElement === document.body;
      if (lost && el instanceof HTMLElement && el.isConnected) el.focus({ preventScroll: true });
    });
  });

  return (
    <Show when={currentDialog()} keyed>
      {(d) => <AppDialog req={d} />}
    </Show>
  );
}

function AppDialog(props: { req: DialogRequest }) {
  let confirmEl: HTMLButtonElement | undefined;
  // Kobalte focuses the first button (Cancel) one task after mount. A destructive ask keeps it there, so a
  // second Enter can't delete; otherwise focus moves on to Confirm.
  onMount(() => !props.req.destructive && setTimeout(() => setTimeout(() => confirmEl?.focus())));
  // Only answer for this request: a closing dialog must never settle the next one in the queue.
  const cancel = () => currentDialog()?.id === props.req.id && settle(false);
  const confirmLabel = () =>
    props.req.confirmLabel ?? (props.req.kind === "alert" ? t("common.ok") : t("common.confirm"));

  return (
    <Dialog open onOpenChange={(open) => !open && cancel()}>
      <DialogContent class="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{props.req.title}</DialogTitle>
          <Show when={props.req.description}>
            <DialogDescription>{props.req.description}</DialogDescription>
          </Show>
        </DialogHeader>
        <DialogFooter>
          <Show when={props.req.kind === "confirm"}>
            <Button variant="outline" onClick={cancel}>
              {props.req.cancelLabel ?? t("common.cancel")}
            </Button>
          </Show>
          <Button
            ref={(el) => (confirmEl = el)}
            variant={props.req.destructive ? "destructive" : "default"}
            onClick={() => currentDialog()?.id === props.req.id && settle(true)}
          >
            {confirmLabel()}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
