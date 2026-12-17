import { A } from "@solidjs/router";
import { ChevronLeft, ChevronRight } from "lucide-solid";
import { buttonVariants } from "~/components/ui/button";
import { t } from "~/i18n";
import { cn } from "~/lib/utils";
import { currentYm, fmtMonth, shiftYm } from "./dates";

const icon = cn(buttonVariants({ variant: "ghost", size: "icon" }), "size-7");

/**
 * Month title with Today / previous / next. They are links to `${base}/calendar/YYYY-MM` (the month lives in
 * the path, R85), so the browser's back button and copied links keep the month.
 */
export function CalendarHeader(props: { base: string; ym: string; due: number }) {
  const href = (ym: string) => `${props.base}/calendar/${ym}`;
  const prev = () => shiftYm(props.ym, -1);
  const next = () => shiftYm(props.ym, 1);
  return (
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1 border-b px-4 py-2">
      <h2 class="text-sm font-semibold" aria-live="polite">
        {fmtMonth(props.ym)}
      </h2>
      <span class="text-xs text-muted-foreground tabular-nums">{t("insights.calendar.due", props.due)}</span>
      <div class="ml-auto flex items-center gap-1">
        <A
          href={href(currentYm())}
          class={cn(buttonVariants({ variant: "outline", size: "sm" }), "h-7 px-2.5 text-xs")}
          title={t("insights.calendar.toToday", fmtMonth(currentYm()))}
        >
          {t("insights.calendar.today")}
        </A>
        <A href={href(prev())} class={icon} aria-label={t("insights.calendar.prev", fmtMonth(prev()))}>
          <ChevronLeft aria-hidden="true" />
        </A>
        <A href={href(next())} class={icon} aria-label={t("insights.calendar.next", fmtMonth(next()))}>
          <ChevronRight aria-hidden="true" />
        </A>
      </div>
    </div>
  );
}
