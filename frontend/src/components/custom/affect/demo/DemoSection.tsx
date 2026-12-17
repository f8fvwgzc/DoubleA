/*
 * Demo helper for the affectUI ports (/dev/affect). Not part of affectUI.
 */
import type { ParentProps } from "solid-js";

/** One labeled block on the /dev/affect page, linking to the affectUI item it was ported from */
export function DemoSection(
  props: ParentProps<{ title: string; slug: string; kind?: "components" | "blocks" }>,
) {
  const href = () => `https://www.affectui.com/${props.kind ?? "components"}/${props.slug}`;
  return (
    <section class="flex flex-col gap-3 border-b border-black/[0.08] py-6 last:border-b-0 dark:border-white/10">
      <header class="flex items-baseline justify-between gap-4">
        <h2 class="text-sm font-semibold">{props.title}</h2>
        <a
          href={href()}
          target="_blank"
          rel="noreferrer"
          class="text-xs text-muted-foreground hover:underline"
        >
          affectUI · {props.slug}
        </a>
      </header>
      <div class="flex flex-wrap items-start gap-4">{props.children}</div>
    </section>
  );
}
