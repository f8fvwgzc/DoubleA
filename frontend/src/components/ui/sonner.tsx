import { For, createSignal } from "solid-js";
import { cn } from "~/lib/utils";

type Toast = { id: number; text: string; kind: "ok" | "error" };
const [toasts, setToasts] = createSignal<Toast[]>([]);
let n = 0;

export function toast(text: string, kind: Toast["kind"] = "ok") {
  const id = ++n;
  setToasts((t) => [...t, { id, text, kind }]);
  setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 4000);
}

export function Toaster() {
  return (
    <div class="pointer-events-none fixed right-4 bottom-4 z-[100] flex w-80 flex-col gap-2">
      <For each={toasts()}>
        {(t) => (
          <div role="status" class={cn("pointer-events-auto rounded-lg border bg-popover px-4 py-3 text-sm shadow-lg animate-in fade-in-0 slide-in-from-bottom-2", t.kind === "error" && "border-destructive/50 text-destructive")}>
            {t.text}
          </div>
        )}
      </For>
    </div>
  );
}
