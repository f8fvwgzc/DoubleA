import { Show } from "solid-js";
import { X } from "lucide-solid";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "~/components/ui/dropdown-menu";
import { t } from "~/i18n";
import type { WorkFilter } from "~/lib/workFilter";
import { useValueName, type FilterField } from "./fields";
import { FieldItems } from "./FieldItems";
import { valuesOf, withValues } from "./ops";

const part = "flex items-center border-l px-1.5";
const press =
  "outline-none hover:bg-accent hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 focus-visible:ring-inset";

/**
 * One active filter, Linear style: "Status | is any of | Backlog, Ready | ×". The values open the field's
 * menu to change them; × removes the filter (then `onRemoved`, to move focus somewhere that stays).
 */
export function FilterChip(props: {
  field: FilterField;
  filter: WorkFilter;
  onChange: (f: WorkFilter) => void;
  onRemoved?: () => void;
}) {
  const name = useValueName();
  /** Chosen values in option order (unknown ones last), as names. */
  const names = () => {
    const chosen = valuesOf(props.filter, props.field.key);
    const order = props.field.options().map((o) => o.value);
    const rank = (v: string) => (order.includes(v) ? order.indexOf(v) : order.length);
    return chosen.toSorted((a, b) => rank(a) - rank(b)).map((v) => name(props.field, v));
  };
  const single = () => {
    const [v, more] = valuesOf(props.filter, props.field.key);
    return more === undefined ? props.field.options().find((o) => o.value === v) : undefined;
  };
  const text = () => {
    const n = names();
    const sep = t("filters.sep");
    return n.length > 2 ? `${n.slice(0, 2).join(sep)} ${t("filters.more", n.length - 2)}` : n.join(sep);
  };
  const remove = () => {
    props.onChange(withValues(props.filter, props.field.key, []));
    props.onRemoved?.();
  };
  return (
    <fieldset class="m-0 inline-flex h-7 max-w-full min-w-0 items-stretch overflow-hidden rounded-md border bg-background p-0 text-xs">
      <legend class="sr-only">{t("filters.group", props.field.label())}</legend>
      <span class="flex items-center gap-1 px-1.5 text-muted-foreground [&_svg]:size-3.5">
        {props.field.icon()}
        {props.field.label()}
      </span>
      <span class={`${part} text-muted-foreground`}>
        {names().length > 1 ? t("filters.op.anyOf") : t("filters.op.is")}
      </span>
      <DropdownMenu>
        <DropdownMenuTrigger
          class={`${part} ${press} min-w-0 gap-1 data-[expanded]:bg-accent`}
          aria-label={t("filters.edit", props.field.label(), names().join(t("filters.sep")))}
        >
          <Show when={single()?.icon}>{(icon) => <span class="flex [&_svg]:size-3.5">{icon()()}</span>}</Show>
          <span class="max-w-56 truncate">{text()}</span>
        </DropdownMenuTrigger>
        <DropdownMenuContent class="max-h-80 w-60 overflow-y-auto">
          <FieldItems field={props.field} filter={props.filter} onChange={props.onChange} />
        </DropdownMenuContent>
      </DropdownMenu>
      <button
        type="button"
        class={`${part} ${press} px-1 text-muted-foreground`}
        aria-label={t("filters.remove", props.field.label())}
        title={t("filters.remove", props.field.label())}
        onClick={remove}
      >
        <X class="size-3" />
      </button>
    </fieldset>
  );
}
