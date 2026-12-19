/* Time buckets, comparison periods and series used by Overview and Advertising. */
import { addDays, daysBetween, iso, parseDay } from "./format";
import { groupSums, MetricKey, metricOf } from "./metrics";

export type Granularity = "day" | "week" | "month";
export type Compare = "previous" | "year";

export const COMPARE_LABEL: Record<Compare, string> = {
  previous: "vs. previous period",
  year: "vs. previous year",
};

export function granularityFor(r: { start: string; end: string }): Granularity {
  const d = daysBetween(r.start, r.end);
  return d <= 92 ? "day" : d <= 400 ? "week" : "month";
}

/** Every bucket in the range, so missing days read as gaps, not as a squeezed axis. */
export function buckets(start: string, end: string, g: Granularity): string[] {
  const out: string[] = [];
  let d = parseDay(start);
  if (g === "week") d = addDays(d, -((d.getDay() + 6) % 7));
  if (g === "month") d = new Date(d.getFullYear(), d.getMonth(), 1);
  const last = parseDay(end);
  while (d <= last) {
    out.push(iso(d));
    d = g === "day" ? addDays(d, 1) : g === "week" ? addDays(d, 7) : new Date(d.getFullYear(), d.getMonth() + 1, 1);
  }
  return out;
}

type Row = Record<string, unknown>;

/** Metric per bucket; a bucket with no imported rows is null (a gap), never zero. */
export function seriesOf(rows: Row[], start: string, end: string, g: Granularity, key: MetricKey, filter?: (r: Row) => boolean): { labels: string[]; values: (number | null)[] } {
  const sums = groupSums(filter ? rows.filter(filter) : rows, (r) => String(r.period).slice(0, 10));
  const labels = buckets(start, end, g);
  return { labels, values: labels.map((b) => (sums.get(b) ? metricOf(sums.get(b)!, key) : null)) };
}

export function bucketLabel(g: Granularity) {
  return (s: string) =>
    g === "month"
      ? parseDay(s).toLocaleDateString(undefined, { month: "short", year: "2-digit" })
      : parseDay(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export function bucketTooltip(g: Granularity) {
  return (s: string) => {
    const d = parseDay(s);
    if (g === "month") return d.toLocaleDateString(undefined, { month: "long", year: "numeric" });
    if (g === "week") return `Week of ${d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
    return d.toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
  };
}

/** The comparison period: same length just before, or the same dates a year earlier. */
export function comparisonRange(r: { start: string; end: string }, compare: Compare): { start: string; end: string } {
  if (compare === "year") {
    const back = (s: string) => {
      const d = parseDay(s);
      const y = new Date(d.getFullYear() - 1, d.getMonth(), d.getDate());
      if (y.getMonth() !== d.getMonth()) y.setDate(0); // 29 Feb -> 28 Feb
      return iso(y);
    };
    return { start: back(r.start), end: back(r.end) };
  }
  const days = daysBetween(r.start, r.end);
  const end = addDays(parseDay(r.start), -1);
  return { start: iso(addDays(end, -(days - 1))), end: iso(end) };
}
