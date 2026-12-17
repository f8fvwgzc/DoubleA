import { createSignal, Show } from "solid-js";
import { Sparkles } from "lucide-solid";
import { useEnhancePrompt, type Enhanced } from "~/api/mutations/agents";
import { Diff } from "~/components/custom/runs/RunTrace";
import { Button } from "~/components/ui/button";
import { t } from "~/i18n";

/**
 * "Improve with AI" (R36): sends the rough description to the prompt enhancer and hands the suggestion to
 * the form, which fills the profile for the person to review, next to the prompt diff the enhancer made.
 * Nothing is saved until they press Save. Errors (403, 400 "configure OpenAI …") show as the server words them.
 */
export function ImproveWithAI(props: {
  description: string;
  name: string;
  agentKey?: string;
  onSuggest: (e: Enhanced) => void;
}) {
  const enhance = useEnhancePrompt();
  const [note, setNote] = createSignal<{ text: string; error: boolean }>();
  const [diff, setDiff] = createSignal<string>();
  const run = () => {
    const description = props.description.trim();
    if (description.length < 3) return setNote({ text: t("agentForm.enhance.tooShort"), error: true });
    setNote(undefined);
    setDiff(undefined);
    enhance.mutate(
      { description, name: props.name.trim() || undefined, key: props.agentKey },
      {
        onSuccess: (e) => {
          props.onSuggest(e);
          setDiff(e.diff || undefined);
          setNote({ text: t("agentForm.enhance.filled"), error: false });
        },
        onError: (e) => setNote({ text: (e as Error).message, error: true }),
      },
    );
  };
  return (
    <div class="flex flex-wrap items-center gap-2">
      <Button type="button" size="sm" variant="outline" disabled={enhance.isPending} onClick={run}>
        <Sparkles class="text-violet-500" />
        {enhance.isPending ? t("agentForm.enhance.running") : t("agentForm.enhance.button")}
      </Button>
      {/* Always in the DOM: a live region added at the moment it speaks is not announced everywhere. */}
      <output class="text-xs text-muted-foreground">{note()?.error ? "" : note()?.text}</output>
      <Show when={note()?.error && note()}>
        {(n) => (
          <p role="alert" class="text-xs text-destructive">
            {n().text}
          </p>
        )}
      </Show>
      <Show when={diff()}>
        {(d) => (
          <details class="w-full rounded-md border text-xs">
            <summary class="cursor-pointer px-2 py-1 text-muted-foreground select-none">
              {t("agentForm.enhance.diff")}
            </summary>
            <Diff diff={d()} />
          </details>
        )}
      </Show>
    </div>
  );
}
