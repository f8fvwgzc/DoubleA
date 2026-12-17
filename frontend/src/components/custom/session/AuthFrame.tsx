import type { ParentProps } from "solid-js";
import { Brand } from "~/components/custom/chrome/Brand";
import { PrefsToggles } from "~/components/custom/chrome/PrefsToggles";

/** Signed-out screens (login, Microsoft callback): brand top-left, theme + language top-right, card centered. */
export function AuthFrame(props: ParentProps) {
  return (
    <div class="relative isolate flex min-h-dvh flex-col bg-muted/40">
      <div
        aria-hidden="true"
        class="pointer-events-none absolute inset-0 -z-10 bg-dots [mask-image:radial-gradient(ellipse_at_center,black_15%,transparent_70%)]"
      />
      <header class="flex h-14 shrink-0 items-center justify-between px-4 sm:px-6">
        <Brand />
        <PrefsToggles />
      </header>
      <main class="flex flex-1 items-start justify-center px-4 pt-[min(14vh,8rem)] pb-16">
        {props.children}
      </main>
    </div>
  );
}
