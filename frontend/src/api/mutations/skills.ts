import { createMutation, useQueryClient } from "@tanstack/solid-query";
import { t } from "~/i18n";
import { useSession } from "~/lib/session";
import { toast } from "~/stores/toast";
import { ok } from "../client";
import * as sdk from "../gen/sdk.gen";
import { keys } from "../keys";

/** One skill of the oce-svc registry (R82). `body` is its SKILL.md; a save that changes it raises `version`. */
export type SkillDoc = { key: string; name: string; description: string; body: string; version: number };

/** What `PUT /agentic/skills` takes: an upsert by key (the server sets the version). */
export type SkillIn = Pick<SkillDoc, "key" | "name" | "description" | "body">;

/** Lowercase letters, digits and hyphens, starting with a letter (oce-svc `KEY`). Fixed once saved. */
export const SKILL_KEY_RE = /^[a-z][a-z0-9-]{1,79}$/;

const str = (v: unknown): v is string => typeof v === "string";

/** The generated list type is a loose dict: keep only rows that carry every registry field. */
export function isSkillDoc(x: unknown): x is SkillDoc {
  if (typeof x !== "object" || x === null) return false;
  const o = x as Record<string, unknown>;
  return str(o.key) && str(o.name) && str(o.description) && str(o.body) && typeof o.version === "number";
}

/**
 * Create or update a skill (agent managers, Cedar `agent.manage`). The dialog shows errors inline, so no
 * error toast here; on success the registry list is refetched (it carries the new version).
 */
export function useSaveSkill() {
  const qc = useQueryClient();
  const s = useSession();
  return createMutation(() => ({
    mutationFn: (body: SkillIn) => ok(sdk.saveSkill({ body })),
    onSuccess: (_r, v) => {
      void qc.invalidateQueries({ queryKey: keys.skills(s.wsId() ?? "") });
      toast.success(t("skills.saved", v.name));
    },
  }));
}
