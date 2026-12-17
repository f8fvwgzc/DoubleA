/*
 * Demo for the affectUI card and data ports (/dev/affect): Progress Tracker, Tips Panel, Date Picker.
 * Not part of affectUI.
 */
import { Show, createSignal } from "solid-js";
import { Flag, FileText, Kanban, SquarePen, Users } from "lucide-solid";
import { DatePicker } from "../components/DatePicker";
import { ProgressTracker, type ProgressStep } from "../components/ProgressTracker";
import { TipKbd, TipsPanel, type Tip } from "../components/TipsPanel";
import { DemoSection } from "./DemoSection";

/** A fresh list per mount, so each tracker owns its icons */
const milestones = (): ProgressStep[] => [
  { id: "spec", label: "Write the onboarding spec", done: true, icon: <FileText /> },
  { id: "design", label: "Design review with the team", done: true, icon: <Users /> },
  { id: "build", label: "Build the sign-up flow", icon: <SquarePen /> },
  { id: "board", label: "Clear the QA board", icon: <Kanban /> },
  { id: "launch", label: "Release to 10% of workspaces", icon: <Flag /> },
];

const SETUP: ProgressStep[] = [
  { id: "team", label: "Create a team" },
  { id: "invite", label: "Invite two teammates" },
  { id: "issue", label: "Create your first issue" },
  { id: "cycle", label: "Start a cycle" },
];

const iso = (d: Date | null) => (d ? d.toLocaleDateString("en-CA") : "none");
const inDays = (n: number) => {
  const d = new Date();
  d.setDate(d.getDate() + n);
  return d;
};
const weekend = (d: Date) => d.getDay() === 0 || d.getDay() === 6;

export function CardsDemo2() {
  const steps0 = milestones();
  const [steps, setSteps] = createSignal(steps0);
  const [tipsOpen, setTipsOpen] = createSignal(true);
  const [taken, setTaken] = createSignal<string[]>([]);
  const [due, setDue] = createSignal<Date | null>(inDays(7));
  const [start, setStart] = createSignal<Date | null>(null);
  const done = () => steps().filter((s) => s.done).length;

  const tip = (t: Omit<Tip, "onAction">): Tip => ({ ...t, onAction: () => setTaken((l) => [...l, t.title]) });
  const tips: Tip[] = [
    tip({
      id: "create",
      title: "Create an issue",
      description: (
        <>
          Press <TipKbd>C</TipKbd> anywhere to create an issue.
        </>
      ),
      action: "Try it",
      primary: true,
    }),
    tip({
      id: "search",
      title: "Find anything",
      description: (
        <>
          Press <TipKbd>⌘K</TipKbd> to jump to any issue or project.
        </>
      ),
      action: "Open search",
    }),
    tip({
      id: "filter",
      title: "Filter a view",
      description: (
        <>
          Press <TipKbd>F</TipKbd> to filter by assignee, label or status.
        </>
      ),
      action: "Show me",
    }),
    tip({
      id: "snooze",
      title: "Clear your inbox",
      description: (
        <>
          Press <TipKbd>H</TipKbd> to snooze an inbox item until later.
        </>
      ),
      action: "Got it",
      doneLabel: "Learned",
    }),
    tip({
      id: "board",
      title: "See the board",
      description: (
        <>
          Press <TipKbd>B</TipKbd> to switch a cycle to the board view.
        </>
      ),
      action: "Switch view",
      doneLabel: "Switched",
    }),
    tip({
      id: "help",
      title: "Every shortcut",
      description: (
        <>
          Press <TipKbd>?</TipKbd> to see all keyboard shortcuts.
        </>
      ),
      action: "Open help",
    }),
  ];

  return (
    <>
      <DemoSection title="Progress Tracker" slug="progress-tracker">
        <div class="flex w-full max-w-[340px] flex-col gap-2">
          <ProgressTracker title="Mobile onboarding" steps={steps0} onChange={(s) => setSteps(s)} />
          <p class="text-xs text-muted-foreground">
            onChange: {done()} of {steps().length} milestones done
          </p>
        </div>
        <ProgressTracker title="Set up your workspace" steps={SETUP} autoPlay interval={1600} />
      </DemoSection>

      <DemoSection title="Tips Panel" slug="tips-panel">
        <div class="flex w-full max-w-[760px] flex-col gap-2">
          <Show
            when={tipsOpen()}
            fallback={
              <button
                type="button"
                class="w-fit cursor-pointer text-xs text-muted-foreground hover:underline"
                onClick={() => setTipsOpen(true)}
              >
                Show the tips again
              </button>
            }
          >
            <TipsPanel title="Keyboard tips" tips={tips} onClose={() => setTipsOpen(false)} />
          </Show>
          <p class="text-xs text-muted-foreground">Actions taken: {taken().join(", ") || "none"}</p>
        </div>
      </DemoSection>

      <DemoSection title="Date Picker" slug="date-picker">
        <div class="flex w-64 flex-col gap-4">
          <DatePicker
            label="Due date"
            hint="Issues past their due date show in red."
            value={due()}
            onChange={setDue}
            min={new Date()}
            name="due"
          />
          <DatePicker
            label="Start date"
            optional
            size="sm"
            hint="Weekdays only."
            error={start() && due() && start()! > due()! ? "Start must be before the due date." : undefined}
            value={start()}
            onChange={setStart}
            isDateDisabled={weekend}
          />
          <DatePicker aria-label="Target release" placeholder="No target" size="lg" disabled />
          <p class="text-xs text-muted-foreground">
            due = {iso(due())} · start = {iso(start())}
          </p>
        </div>
      </DemoSection>
    </>
  );
}
