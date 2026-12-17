import { createSignal, For, Show } from "solid-js";
import { ChevronRight, Library, Plus } from "lucide-solid";
import { isSkillDoc, type SkillDoc } from "~/api/mutations/skills";
import { useSkills } from "~/api/queries/runs";
import { Agentic } from "~/components/custom/common/Agentic";
import { Button } from "~/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "~/components/ui/card";
import { Skeleton } from "~/components/ui/misc";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { SkillDialog } from "./SkillDialog";

/**
 * The skill registry (R82, oce-svc): skills agents can be given, each a SKILL.md. Agent managers create and
 * edit them; everyone else who may use agents opens one read-only. Agentic only; guests see nothing.
 */
export function SkillsCard() {
  const s = useSession();
  return (
    <Agentic>
      <Show when={s.can("agent.use")}>
        <SkillsBody />
      </Show>
    </Agentic>
  );
}

/** Which skill the dialog shows: none for a new one. */
type Target = { skill?: SkillDoc };

function SkillsBody() {
  const s = useSession();
  const skills = useSkills(s.wsId);
  const [target, setTarget] = createSignal<Target>();
  const manage = () => s.can("agent.manage") && !s.readOnly();
  // `data` only after success: a pending read would put the whole page back under Suspense.
  const list = () => (skills.isSuccess ? (skills.data as unknown[]).filter(isSkillDoc) : []);
  return (
    <section aria-labelledby="org-skills-title">
      <Card class="gap-0 overflow-hidden py-0">
        <CardHeader class="flex items-start justify-between gap-4 border-b px-4 py-4">
          <div class="grid min-w-0 gap-1.5">
            <CardTitle class="flex items-center gap-2">
              <Library class="size-4 shrink-0 text-muted-foreground" />
              <h2 id="org-skills-title">{t("skills.title")}</h2>
            </CardTitle>
            <CardDescription>{t("skills.desc")}</CardDescription>
          </div>
          <Show when={manage()}>
            <Button size="sm" variant="outline" class="shrink-0" onClick={() => setTarget({})}>
              <Plus />
              {t("skills.newSkill")}
            </Button>
          </Show>
        </CardHeader>
        <Show when={skills.isSuccess} fallback={<Pending error={skills.isError} retry={skills.refetch} />}>
          <Show
            when={list().length > 0}
            fallback={
              <div class="flex flex-col gap-1 px-4 py-5 text-sm">
                <p class="font-medium">{t("skills.empty")}</p>
                <p class="text-muted-foreground">{t("skills.emptyHint")}</p>
              </div>
            }
          >
            <ul aria-label={t("skills.list")} class="divide-y">
              <For each={list()}>
                {(k) => <SkillRow skill={k} manage={manage()} onOpen={() => setTarget({ skill: k })} />}
              </For>
            </ul>
          </Show>
        </Show>
        <Show when={target()} keyed>
          {(x) => (
            <SkillDialog
              skill={x.skill}
              readOnly={!manage()}
              taken={list().map((k) => k.key)}
              onClose={() => setTarget(undefined)}
            />
          )}
        </Show>
      </Card>
    </section>
  );
}

/** One skill; the whole row opens it (to edit for agent managers, to read for everyone else). */
function SkillRow(props: { skill: SkillDoc; manage: boolean; onOpen: () => void }) {
  const k = () => props.skill;
  return (
    <li>
      <button
        type="button"
        aria-haspopup="dialog"
        title={props.manage ? t("skills.edit", k().name) : t("skills.view", k().name)}
        onClick={() => props.onOpen()}
        class="group flex w-full items-start gap-3 px-4 py-2.5 text-left transition-colors outline-none hover:bg-accent/50 focus-visible:bg-accent/50 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:ring-inset"
      >
        <div class="min-w-0 flex-1">
          <div class="flex min-w-0 items-baseline gap-2">
            <span class="truncate text-sm font-medium">{k().name}</span>
            <span class="truncate font-mono text-xs text-muted-foreground">{k().key}</span>
          </div>
          <Show when={k().description}>
            <p class="mt-0.5 line-clamp-2 text-xs text-muted-foreground">{k().description}</p>
          </Show>
        </div>
        <span class="shrink-0 pt-0.5 text-xs text-muted-foreground tabular-nums">
          {t("skills.version", k().version)}
        </span>
        <ChevronRight
          aria-hidden="true"
          class="mt-0.5 size-4 shrink-0 text-muted-foreground/60 transition-colors group-hover:text-foreground"
        />
      </button>
    </li>
  );
}

/** While the registry loads: two placeholder rows, or why it failed with a retry. */
function Pending(props: { error: boolean; retry: () => unknown }) {
  return (
    <Show
      when={props.error}
      fallback={
        <div class="flex flex-col gap-2 px-4 py-3" aria-busy="true">
          <Skeleton class="h-5 w-1/2" />
          <Skeleton class="h-5 w-1/3" />
        </div>
      }
    >
      <div class="flex items-center gap-3 px-4 py-4 text-sm text-muted-foreground">
        <p role="alert">{t("skills.loadFailed")}</p>
        <Button size="sm" variant="ghost" class="h-7" onClick={() => void props.retry()}>
          {t("common.retry")}
        </Button>
      </div>
    </Show>
  );
}
