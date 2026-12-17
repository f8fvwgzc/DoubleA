import { DialogHost } from "./DialogHost";
import { ToastAnnouncer } from "./ToastAnnouncer";
import { Toaster } from "./Toaster";

/** Toasts + app dialogs, driven by src/stores/toast.ts and src/stores/dialog.ts (R63). Mounted once in main.tsx. */
export function FeedbackHost() {
  return (
    <>
      <Toaster />
      <ToastAnnouncer />
      <DialogHost />
    </>
  );
}
