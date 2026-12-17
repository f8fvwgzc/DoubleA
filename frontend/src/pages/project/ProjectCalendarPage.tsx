import { createMemo, Show } from "solid-js";
import { useParams } from "@solidjs/router";
import { LoadingBlock } from "~/components/custom/common/LoadingBlock";
import { CalendarGrid } from "~/components/custom/project/calendar/CalendarGrid";
import { CalendarHeader } from "~/components/custom/project/calendar/CalendarHeader";
import { parseYm } from "~/components/custom/project/calendar/dates";
import { dueInMonth, entriesByDay } from "~/components/custom/project/calendar/entries";
import { useProjectCtx } from "~/components/custom/project/ProjectContext";
import { Skeleton } from "~/components/ui/misc";

/**
 * "/project/:id/calendar/:month?" (R85): the month's issues by due date, plus milestone and project target
 * dates. `month` is "YYYY-MM"; missing or invalid shows the current month.
 */
export default function ProjectCalendarPage() {
  const params = useParams<{ month?: string }>();
  const ctx = useProjectCtx();
  const ym = () => parseYm(params.month);
  const days = createMemo(() => entriesByDay(ctx.project(), ctx.issues()));
  return (
    <div class="flex flex-col">
      <CalendarHeader base={ctx.base()} ym={ym()} due={dueInMonth(ctx.issues(), ym())} />
      <Show
        when={!ctx.loading()}
        fallback={
          <LoadingBlock class="m-4">
            <Skeleton class="h-96" />
          </LoadingBlock>
        }
      >
        <CalendarGrid ym={ym()} days={days()} />
      </Show>
    </div>
  );
}
