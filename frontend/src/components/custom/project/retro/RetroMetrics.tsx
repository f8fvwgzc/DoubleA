import { t } from "~/i18n";
import { fmtNumber } from "~/i18n/format";
import { StatRow, StatTile } from "../reports/StatTile";
import type { RetroData } from "./retro";

/** "3.5 days" / "3.5日" in the UI language; a dash when there is nothing to measure. */
const days = (n: number | null) =>
  n === null
    ? "—"
    : fmtNumber(n, { style: "unit", unit: "day", unitDisplay: "long", maximumFractionDigits: 1 });

/** Completed, canceled, time to done (median, average), on-time rate and throughput. */
export function RetroMetrics(props: { data: RetroData }) {
  const d = () => props.data;
  return (
    <StatRow class="sm:grid-cols-3 xl:grid-cols-6">
      <StatTile label={t("insights.retro.completed")} value={fmtNumber(d().completed.length)} />
      <StatTile label={t("insights.retro.canceled")} value={fmtNumber(d().canceled.length)} />
      <StatTile
        label={t("insights.retro.median")}
        value={days(d().median)}
        hint={t("insights.retro.cycleHint")}
      />
      <StatTile
        label={t("insights.retro.average")}
        value={days(d().average)}
        hint={t("insights.retro.cycleHint")}
      />
      <StatTile
        label={t("insights.retro.onTime")}
        value={d().onTime.of ? fmtNumber(d().onTime.n / d().onTime.of, { style: "percent" }) : "—"}
        hint={
          d().onTime.of
            ? t("insights.retro.onTimeHint", d().onTime.n, d().onTime.of)
            : t("insights.retro.noDue")
        }
      />
      <StatTile
        label={t("insights.retro.throughput")}
        value={
          d().throughput === null
            ? "—"
            : t("insights.retro.perWeek", fmtNumber(d().throughput!, { maximumFractionDigits: 1 }))
        }
        hint={t("insights.retro.throughputHint")}
      />
    </StatRow>
  );
}
