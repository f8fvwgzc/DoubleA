import { createSignal } from "solid-js";
import { Send } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { Textarea } from "~/components/ui/input";
import { t } from "~/i18n";

/**
 * Insert a message into the live run: Codex steers the running turn; an OpenClaw Enterprise run (R88) takes it as
 * its next turn.
 * It shows in the log when the run echoes it back (`user.message`), not before.
 */
export function RunComposer(props: {
  busy: boolean;
  paused: boolean;
  onSend: (text: string) => Promise<unknown>;
}) {
  const [text, setText] = createSignal("");
  const send = async (e: Event) => {
    e.preventDefault();
    const v = text().trim();
    if (!v || props.busy) return;
    try {
      await props.onSend(v);
      setText("");
    } catch {
      /* toast already shown; keep the text so it can be sent again */
    }
  };
  return (
    <form onSubmit={send} class="flex items-end gap-2 border-t p-3">
      <Textarea
        rows={2}
        aria-label={t("runs.composer.label")}
        placeholder={props.paused ? t("runs.composer.note") : t("runs.composer.steer")}
        class="min-h-0 resize-none text-sm"
        value={text()}
        onInput={(e) => setText(e.currentTarget.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && !e.shiftKey && !e.isComposing) send(e);
        }}
      />
      <Button
        type="submit"
        size="icon"
        aria-label={t("runs.composer.send")}
        disabled={props.busy || !text().trim()}
      >
        <Send />
      </Button>
    </form>
  );
}
