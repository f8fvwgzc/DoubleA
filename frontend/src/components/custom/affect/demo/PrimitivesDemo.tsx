/*
 * Demo of the ported affectUI primitives (/dev/affect). Sample data is DoubleA's own.
 */
import { createSignal, For, Show } from "solid-js";
import { CircleCheck, Inbox, Plus } from "lucide-solid";
import { Button } from "~/components/ui/button";
import { Input } from "~/components/ui/input";
import { Avatar, AvatarGroup } from "../components/Avatar";
import { Badge } from "../components/Badge";
import { Checkbox } from "../components/Checkbox";
import { EmptyState } from "../components/EmptyState";
import { FormField } from "../components/FormField";
import { Kbd } from "../components/Kbd";
import { Loading, Skeleton } from "../components/Skeleton";
import { Spinner } from "../components/Spinner";
import { Switch } from "../components/Switch";
import { DemoSection } from "./DemoSection";

const TEAM = [
  { name: "Mara Lindqvist", status: "online" as const },
  { name: "Jonas Weber" },
  { name: "Aiko Tanaka", status: "away" as const },
  { name: "Priya Raman" },
  { name: "Tomás Ortega" },
  { name: "Lena Novak" },
];

const ROWS = [
  "ENG-142 Fix login redirect loop",
  "ENG-151 Cache issue list in IndexedDB",
  "ENG-157 Board drag",
];

export function PrimitivesDemo() {
  const [picked, setPicked] = createSignal<string[]>([ROWS[0]]);
  const all = () => picked().length === ROWS.length;
  const some = () => picked().length > 0 && !all();
  const toggle = (r: string) => setPicked((p) => (p.includes(r) ? p.filter((x) => x !== r) : [...p, r]));
  const [title, setTitle] = createSignal("");
  const [loading, setLoading] = createSignal(true);

  return (
    <div>
      <DemoSection title="Badge" slug="badge">
        <Badge tone="info" live>
          In progress
        </Badge>
        <Badge tone="warning" dot>
          Needs review
        </Badge>
        <Badge tone="success" icon={<CircleCheck />}>
          Done
        </Badge>
        <Badge tone="danger" dot>
          Blocked
        </Badge>
        <Badge>Backlog</Badge>
        <Badge tone="purple" size="md">
          Feature
        </Badge>
        <Badge tone="danger" count={128} />
        <Badge count={7} />
      </DemoSection>

      <DemoSection title="Avatar" slug="avatar">
        <For each={[20, 24, 32, 40] as const}>{(s) => <Avatar name="Mara Lindqvist" size={s} />}</For>
        <Avatar name="Jonas Weber" status="online" />
        <Avatar name="Aiko Tanaka" status="busy" />
        <Avatar name="Engineering" shape="square" />
        <Avatar />
        <AvatarGroup people={TEAM} max={4} size={24} />
      </DemoSection>

      <DemoSection title="Kbd" slug="kbd">
        <span class="flex items-center gap-1.5 text-sm">
          Create issue <Kbd keys="c" />
        </span>
        <span class="flex items-center gap-1.5 text-sm">
          Command menu <Kbd keys={["mod", "k"]} />
        </span>
        <span class="flex items-center gap-1.5 text-sm">
          Close <Kbd keys="esc" size="md" />
        </span>
        <span class="flex items-center gap-1.5 text-sm">
          Move <Kbd keys={["alt", "up"]} size="md" />
        </span>
      </DemoSection>

      <DemoSection title="Spinner" slug="spinner">
        <Spinner />
        <Spinner size={20} class="text-[#0a84ff]" />
        <span class="flex items-center gap-2 text-sm text-muted-foreground">
          <Spinner label="Syncing" /> Syncing issues…
        </span>
      </DemoSection>

      <DemoSection title="Skeleton" slug="skeleton">
        <div class="flex w-80 flex-col gap-2">
          <Button size="sm" variant="outline" class="w-fit" onClick={() => setLoading((v) => !v)}>
            {loading() ? "Show data" : "Show loading"}
          </Button>
          <Show
            when={loading()}
            fallback={
              <For each={ROWS}>
                {(r, i) => (
                  <div class="flex items-center gap-2 text-[13px] leading-5">
                    <Avatar name={TEAM[i()].name} size={20} />
                    {r}
                  </div>
                )}
              </For>
            }
          >
            <Loading label="Loading issues" class="flex flex-col gap-2">
              <For each={[1, 2, 3]}>
                {() => (
                  <div class="flex items-center gap-2">
                    <Skeleton width={20} height={20} radius="50%" />
                    <Skeleton line width="70%" height={10} class="flex-1 text-[13px] leading-5" />
                  </div>
                )}
              </For>
            </Loading>
          </Show>
        </div>
      </DemoSection>

      <DemoSection title="Switch" slug="switch">
        <div class="flex w-80 flex-col gap-3">
          <Switch label="Email me about mentions" description="Only when someone @-mentions you" checked />
          <Switch label="Show sub-issues on the board" placement="end" />
          <Switch label="Compact rows" size="sm" />
          <Switch label="Realtime over WebSocket" disabled />
        </div>
      </DemoSection>

      <DemoSection title="Checkbox" slug="checkbox">
        <div class="flex w-80 flex-col gap-2">
          <Checkbox
            label="Select all"
            checked={all()}
            indeterminate={some()}
            onChange={() => setPicked(all() ? [] : [...ROWS])}
          />
          <For each={ROWS}>
            {(r) => <Checkbox label={r} checked={picked().includes(r)} onChange={() => toggle(r)} />}
          </For>
          <Checkbox label="I understand this deletes the team" error="Tick this to continue" />
        </div>
        <div class="flex w-72 flex-col gap-2">
          <Checkbox variant="card" label="Triage" description="New issues land in Triage first" checked />
          <Checkbox variant="card" label="Cycles" description="Two-week cycles for this team" />
        </div>
      </DemoSection>

      <DemoSection title="Form field" slug="form-field">
        <FormField
          class="w-72"
          label="Issue title"
          required
          hint="Short and specific"
          error={title().length > 40 ? "Keep it under 40 characters" : undefined}
          counter={`${title().length}/40`}
        >
          {(c) => <Input {...c} value={title()} onInput={(e) => setTitle(e.currentTarget.value)} />}
        </FormField>
        <FormField class="w-72" label="Team key" optional hint="Used in issue ids, e.g. ENG-142">
          {(c) => <Input {...c} placeholder="ENG" />}
        </FormField>
      </DemoSection>

      <DemoSection title="Empty state" slug="empty-state">
        <EmptyState
          class="w-96"
          icon={<Inbox />}
          title="Inbox zero"
          text="Mentions, assignments and status changes will show up here."
        />
        <EmptyState
          class="w-96"
          title="No issues in this view"
          text="Change the filters or create the first issue."
          action={
            <Button size="sm" variant="outline">
              <Plus /> New issue
            </Button>
          }
        />
      </DemoSection>
    </div>
  );
}
