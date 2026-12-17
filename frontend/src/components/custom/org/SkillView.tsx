import { Show } from "solid-js";
import type { SkillDoc } from "~/api/mutations/skills";
import { Textarea } from "~/components/ui/input";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";

/** Read-only: the description and the SKILL.md body as written (monospace, scrolls when long). */
export function SkillView(props: { skill?: SkillDoc }) {
  return (
    <div class="flex flex-col gap-3 text-sm">
      <p class={cn(!props.skill?.description && "text-muted-foreground")}>
        {props.skill?.description || t("skills.dialog.noDescription")}
      </p>
      <Show
        when={props.skill?.body}
        fallback={<p class="text-muted-foreground">{t("skills.dialog.noBody")}</p>}
      >
        {/* Read-only text area: focusable and scrollable by keyboard, and read out as the body. */}
        <Textarea
          readOnly
          rows={16}
          spellcheck={false}
          aria-label={t("skills.fields.body")}
          class="resize-y bg-muted/40 font-mono text-xs leading-relaxed"
          value={props.skill?.body ?? ""}
        />
      </Show>
    </div>
  );
}
