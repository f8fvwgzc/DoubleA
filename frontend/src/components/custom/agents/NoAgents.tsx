import { A } from "@solidjs/router";
import { Bot } from "lucide-solid";
import { t } from "~/i18n";
import { AGENTS_SETUP } from "~/lib/agents/consts";
import { useCanCreateAgents } from "~/lib/agents/usable";
import { cn } from "~/lib/utils";

/**
 * "No agents yet" (R89: none is built in). People who may create agents get a link to the agents card on
 * /organization; others are told to ask an admin. `compact` for one line in a bar or a menu.
 */
export function NoAgents(props: { compact?: boolean; class?: string }) {
  const canCreate = useCanCreateAgents();
  return (
    <output
      class={cn(
        "flex text-sm text-muted-foreground",
        props.compact ? "items-center gap-1.5" : "flex-col items-center gap-1 p-4 text-center",
        props.class,
      )}
    >
      <span class={cn("flex items-center gap-1.5", !props.compact && "font-medium text-foreground")}>
        <Bot aria-hidden="true" class="size-4 text-violet-500" />
        {t("agents.none.title")}
      </span>
      {canCreate() ? (
        <A
          href={AGENTS_SETUP}
          class="rounded-sm text-primary underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          {t("agents.none.create")}
        </A>
      ) : (
        <span>{t("agents.none.ask")}</span>
      )}
    </output>
  );
}
