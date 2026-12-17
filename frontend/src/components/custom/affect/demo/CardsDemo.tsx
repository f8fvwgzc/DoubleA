/*
 * Demo for the affectUI card and data ports (/dev/affect): Card, Change Summary, and CardsDemo2.
 * Not part of affectUI.
 */
import { For, createSignal } from "solid-js";
import { Ellipsis, FolderKanban } from "lucide-solid";
import { cn } from "~/lib/utils";
import { Card, CardContent, CardFooter, CardHeader } from "../components/AffectCard";
import { Badge } from "../components/Badge";
import { ChangeSummary, type MetricChange } from "../components/ChangeSummary";
import { FOCUS } from "../tones";
import { CardsDemo2 } from "./CardsDemo2";
import { DemoSection } from "./DemoSection";

const PROJECTS = [
  { id: "web", name: "Web app relaunch", lead: "Mira", open: 12, tone: "info", status: "In progress" },
  { id: "api", name: "Public API v2", lead: "Tomas", open: 4, tone: "warning", status: "At risk" },
  { id: "onb", name: "Mobile onboarding", lead: "Ana", open: 0, tone: "success", status: "Done" },
] as const;

const WEEK: MetricChange[] = [
  { label: "Issues closed", change: "Up 18% to 42", tone: "good" },
  { label: "Cycle time", change: "Down to 2.4 days", tone: "good", direction: "down" },
  { label: "Open bugs", change: "Up 3 to 17", tone: "bad", direction: "up" },
  { label: "Scope added", change: "No change – 6 issues", tone: "neutral" },
];

const MONTH: MetricChange[] = [
  { label: "Issues closed", change: "Up 9% to 171", tone: "good" },
  { label: "Cycle time", change: "Up to 3.1 days", tone: "bad", direction: "up" },
  { label: "Triage backlog", change: "Down 40% to 12", tone: "good", direction: "down" },
];

const ICON_BUTTON = cn(
  "grid size-7 cursor-pointer place-items-center rounded-md text-black/45 hover:bg-black/[0.045] dark:text-white/50 dark:hover:bg-white/[0.07]",
  FOCUS,
);

export function CardsDemo() {
  const [selected, setSelected] = createSignal("web");
  const [opened, setOpened] = createSignal(0);
  const [period, setPeriod] = createSignal<"week" | "month">("week");

  return (
    <>
      <DemoSection title="Card" slug="card">
        <Card class="w-72">
          <CardHeader
            title="Cycle 14"
            description="Dec 9 – Dec 22 · 18 of 31 issues done"
            icon={<FolderKanban />}
            action={
              <button
                type="button"
                aria-label="Cycle actions"
                class={ICON_BUTTON}
                onClick={() => setOpened((n) => n + 1)}
              >
                <Ellipsis class="size-4" />
              </button>
            }
          />
          <CardContent>Ship the board filters and the new inbox before the holiday freeze.</CardContent>
          <CardFooter>
            <Badge tone="info" dot>
              In progress
            </Badge>
            <span class="ms-auto">Menu opened {opened()}×</span>
          </CardFooter>
        </Card>

        <ul class="m-0 grid w-72 list-none gap-2 p-0" aria-label="Projects">
          <For each={PROJECTS}>
            {(p) => (
              <Card as="li" interactive selected={selected() === p.id}>
                <CardHeader
                  title={
                    <button
                      type="button"
                      aria-pressed={selected() === p.id}
                      onClick={() => setSelected(p.id)}
                    >
                      {p.name}
                    </button>
                  }
                  description={`Lead: ${p.lead} · ${p.open} open issues`}
                  action={<Badge tone={p.tone}>{p.status}</Badge>}
                />
              </Card>
            )}
          </For>
        </ul>
      </DemoSection>

      <DemoSection title="Change Summary" slug="change-summary">
        <div class="flex w-full max-w-[480px] flex-col gap-2">
          <fieldset class="m-0 flex gap-1 border-0 p-0 text-xs">
            <legend class="sr-only">Period</legend>
            <For each={["week", "month"] as const}>
              {(p) => (
                <button
                  type="button"
                  aria-pressed={period() === p}
                  class={cn(
                    "cursor-pointer rounded-md px-2 py-1 text-muted-foreground aria-pressed:bg-accent aria-pressed:text-foreground",
                    FOCUS,
                  )}
                  onClick={() => setPeriod(p)}
                >
                  This {p}
                </button>
              )}
            </For>
          </fieldset>
          <ChangeSummary
            period={period() === "week" ? "This week" : "This month"}
            changes={period() === "week" ? WEEK : MONTH}
          />
        </div>
        <ChangeSummary class="max-w-[360px]" title="Cycle 13 vs 12" changes={WEEK.slice(0, 2)} />
      </DemoSection>

      <CardsDemo2 />
    </>
  );
}
