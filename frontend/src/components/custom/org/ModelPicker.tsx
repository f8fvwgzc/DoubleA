import { createEffect, createMemo, createSignal, For, Show } from "solid-js";
import { createStore, reconcile } from "solid-js/store";
import { LoaderCircle, RefreshCw } from "lucide-solid";
import type { ModelChoice, OpenAiOut } from "~/api/types";
import { useSaveSetting } from "~/api/mutations/org";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { ModelRow, type Draft } from "./ModelRow";

const DAY = 86_400;

/** Choose the models agents may use: enable, reasoning efforts, default effort, one default model (R59). */
export function ModelPicker(props: { openai: OpenAiOut }) {
  const m = useSaveSetting();
  const [draft, setDraft] = createStore<Record<string, Draft>>({});
  const [def, setDef] = createSignal<string | null>(null);
  const [older, setOlder] = createSignal(false);
  const [dirty, setDirty] = createSignal(false);

  // Server state → draft, unless the admin is editing.
  createEffect(() => {
    const o = props.openai;
    if (dirty()) return;
    const next: Record<string, Draft> = {};
    for (const c of o.models)
      next[c.id] = { on: true, efforts: [...c.efforts], effort: c.default_effort ?? null };
    setDraft(reconcile(next));
    setDef(o.default_model ?? null);
  });

  const cut = () => Date.now() / 1000 - props.openai.recent_days * DAY;
  const shown = createMemo(() =>
    props.openai.catalog.filter((x) => older() || x.created >= cut() || draft[x.id]?.on),
  );
  const hidden = () => props.openai.catalog.length - shown().length;
  const enabled = () => Object.entries(draft).filter(([, d]) => d.on);
  const saving = () => m.models.isPending;
  // Save and Refresh both rewrite the workspace's OpenAI settings: one at a time, or one undoes the other.
  const busy = () => saving() || m.refreshModels.isPending;

  const change = (id: string, d: Draft) => {
    setDirty(true);
    setDraft(id, d);
    if (d.on && !def()) setDef(id);
    if (!d.on && def() === id) setDef(enabled().find(([k]) => k !== id)?.[0] ?? null);
  };
  const save = () => {
    const models: ModelChoice[] = enabled().map(([id, d]) => ({
      id,
      efforts: d.efforts,
      default_effort: d.effort,
    }));
    // The toasts come from the mutation (useSaveSetting); only the draft is this page's.
    m.models.mutate({ models, default_model: def() }, { onSuccess: () => setDirty(false) });
  };

  return (
    <section class="flex flex-col gap-2 border-t pt-4" aria-label={t("org.models.title")}>
      <div class="flex items-center gap-2">
        <h3 class="text-sm font-medium">{t("org.models.title")}</h3>
        <span class="text-xs text-muted-foreground">
          {t("org.models.recent", Math.round(props.openai.recent_days / 30))}
        </span>
        <Button
          variant="ghost"
          size="sm"
          class="ml-auto"
          disabled={busy()}
          onClick={() => m.refreshModels.mutate()}
        >
          <RefreshCw class={m.refreshModels.isPending ? "animate-spin" : ""} /> {t("org.models.refresh")}
        </Button>
      </div>
      <Show
        when={shown().length}
        fallback={<p class="text-sm text-muted-foreground">{t("org.models.none")}</p>}
      >
        {/* Locked while saving (the server checks each new model and effort, a few seconds): a change made
            meanwhile would be reset when the saved list comes back. */}
        <ul
          class={cn("flex flex-col divide-y rounded-md border", saving() && "pointer-events-none opacity-60")}
          inert={saving()}
          aria-busy={saving()}
        >
          <For each={shown()}>
            {(x) => (
              <ModelRow
                model={x}
                draft={draft[x.id] ?? { on: false, efforts: [], effort: null }}
                isDefault={def() === x.id}
                onChange={(d) => change(x.id, d)}
                onDefault={() => {
                  setDirty(true);
                  setDef(x.id);
                }}
              />
            )}
          </For>
        </ul>
      </Show>
      <div class="flex items-center gap-3">
        <Button disabled={!dirty() || busy()} aria-busy={saving()} onClick={save}>
          <Show when={saving()}>
            <LoaderCircle class="animate-spin motion-reduce:animate-none" />
          </Show>
          {saving() ? t("common.saving") : t("org.models.save")}
        </Button>
        <Show when={hidden() > 0 || older()}>
          <label class="flex items-center gap-1.5 text-xs text-muted-foreground">
            <input type="checkbox" checked={older()} onChange={(e) => setOlder(e.currentTarget.checked)} />
            {t("org.models.showOlder", hidden())}
          </label>
        </Show>
        <span class="ml-auto text-xs text-muted-foreground">
          {t("org.models.enabled", enabled().length)}
          {def() ? ` · ${t("org.models.defaultIs", def()!)}` : ""}
        </span>
      </div>
    </section>
  );
}
