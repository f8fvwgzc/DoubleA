import { createUniqueId } from "solid-js";
import { projectStatusLabel } from "~/api/types";
import { Input } from "~/components/ui/input";
import { Select } from "~/components/ui/select";
import { t } from "~/i18n";
import { FieldError } from "../common/FieldError";
import { describedBy, noImeSubmit, type Errors } from "../team/formKit";
import { FormField } from "../team/FormField";
import { PROJECT_STATUSES, type ProjectForm } from "./projectForm";

type Plan = "status" | "start" | "target";

/**
 * Status, start date and target date of a new project: three cells of the dialog's grid. Dates are native
 * date inputs (the browser's own picker, keyboard support and locale). Each control registers itself in
 * `els` under its server field name, so the dialog can focus the first invalid one.
 */
export function ProjectPlanFields(props: {
  form: ProjectForm;
  errors: Errors;
  els: Partial<Record<string, HTMLElement>>;
  onChange: <K extends Plan>(field: K, value: ProjectForm[K]) => void;
}) {
  const ids = { start: createUniqueId(), target: createUniqueId() };
  const errIds = { status: createUniqueId(), start: createUniqueId(), target: createUniqueId() };
  return (
    <>
      {/* Registered as a box: the dialog focuses the Select's trigger button inside it. */}
      <div ref={(el) => (props.els.status = el)} class="flex min-w-0 flex-col gap-1.5">
        <span aria-hidden="true" class="text-sm leading-none font-medium select-none">
          {t("org.createProject.status")}
        </span>
        <Select
          aria-label={t("org.createProject.status")}
          value={props.form.status}
          onChange={(v) => props.onChange("status", v)}
          options={PROJECT_STATUSES.map((v) => ({ value: v, label: projectStatusLabel(v) }))}
        />
        <FieldError id={errIds.status} message={props.errors.status} />
      </div>
      <FormField
        for={ids.start}
        label={t("org.createProject.startDate")}
        errorId={errIds.start}
        error={props.errors.start_date}
      >
        <Input
          ref={(el) => (props.els.start_date = el)}
          id={ids.start}
          type="date"
          aria-invalid={props.errors.start_date ? true : undefined}
          aria-describedby={describedBy(props.errors.start_date && errIds.start)}
          value={props.form.start}
          onInput={(e) => props.onChange("start", e.currentTarget.value)}
          onKeyDown={noImeSubmit}
        />
      </FormField>
      <FormField
        for={ids.target}
        label={t("org.createProject.targetDate")}
        errorId={errIds.target}
        error={props.errors.target_date}
      >
        <Input
          ref={(el) => (props.els.target_date = el)}
          id={ids.target}
          type="date"
          aria-invalid={props.errors.target_date ? true : undefined}
          aria-describedby={describedBy(props.errors.target_date && errIds.target)}
          value={props.form.target}
          onInput={(e) => props.onChange("target", e.currentTarget.value)}
          onKeyDown={noImeSubmit}
        />
      </FormField>
    </>
  );
}
