import { countAxis, money, moneyAxis, num, pct, times, toNum, Value } from "./format";

export type MetricKey =
  | "cost"
  | "conversions_value"
  | "conversions"
  | "roas"
  | "cost_per_conversion"
  | "clicks"
  | "impressions"
  | "ctr"
  | "avg_cpc"
  | "conversion_rate";

export interface MetricDef {
  key: MetricKey;
  label: string;
  /** "up": higher is better; "down": lower is better; "neutral": volume, grey deltas. */
  direction: "up" | "down" | "neutral";
  tone: "accent" | "money";
  additive: boolean;
  count: boolean;
  tip: string;
  fmt: (v: Value, currency: string | null) => string;
  short: (v: Value, currency: string | null) => string;
  axis: (v: number, currency: string | null) => string;
}

const m = (v: Value, c: string | null) => money(v, c);
const mc = (v: Value, c: string | null) => money(v, c, { compact: true });
const maxis = moneyAxis;

export const METRICS: Record<MetricKey, MetricDef> = {
  cost: {
    key: "cost",
    label: "Spend",
    direction: "neutral",
    tone: "money",
    additive: true,
    count: false,
    tip: "What Google charged for clicks and impressions in the period.",
    fmt: m,
    short: mc,
    axis: maxis,
  },
  conversions_value: {
    key: "conversions_value",
    label: "Conv. value",
    direction: "up",
    tone: "money",
    additive: true,
    count: false,
    tip: "Value Google Ads assigns to conversions. Google-reported, not verified sales or revenue.",
    fmt: m,
    short: mc,
    axis: maxis,
  },
  conversions: {
    key: "conversions",
    label: "Conversions",
    direction: "up",
    tone: "accent",
    additive: true,
    count: true,
    tip: "Conversions Google Ads counted, by the date of the click. Google-reported: a conversion is not necessarily a sale or a qualified lead.",
    fmt: (v) => num(v, 2),
    short: (v) => num(v, 1, { compact: true }),
    axis: countAxis,
  },
  roas: {
    key: "roas",
    label: "ROAS",
    direction: "up",
    tone: "accent",
    additive: false,
    count: false,
    tip: "Google-reported conversion value divided by spend (return on ad spend). It is not profit: costs, refunds and margins are not included.",
    fmt: (v) => times(v),
    short: (v) => times(v),
    axis: (v) => `${v}×`,
  },
  cost_per_conversion: {
    key: "cost_per_conversion",
    label: "Cost / conv.",
    direction: "down",
    tone: "accent",
    additive: false,
    count: false,
    tip: "Spend divided by Google-reported conversions. Not the same as customer acquisition cost. Lower is better.",
    fmt: m,
    short: mc,
    axis: maxis,
  },
  clicks: {
    key: "clicks",
    label: "Clicks",
    direction: "up",
    tone: "accent",
    additive: true,
    count: true,
    tip: "Clicks on your ads.",
    fmt: (v) => num(v),
    short: (v) => num(v, 0, { compact: true }),
    axis: countAxis,
  },
  impressions: {
    key: "impressions",
    label: "Impressions",
    direction: "neutral",
    tone: "accent",
    additive: true,
    count: true,
    tip: "Times your ads were shown.",
    fmt: (v) => num(v),
    short: (v) => num(v, 0, { compact: true }),
    axis: countAxis,
  },
  ctr: {
    key: "ctr",
    label: "CTR",
    direction: "up",
    tone: "accent",
    additive: false,
    count: false,
    tip: "Clicks divided by impressions.",
    fmt: (v) => pct(v),
    short: (v) => pct(v),
    axis: (v) => pct(v, 1),
  },
  avg_cpc: {
    key: "avg_cpc",
    label: "Avg. CPC",
    direction: "down",
    tone: "accent",
    additive: false,
    count: false,
    tip: "Spend divided by clicks.",
    fmt: m,
    short: m,
    axis: maxis,
  },
  conversion_rate: {
    key: "conversion_rate",
    label: "Conv. rate",
    direction: "up",
    tone: "accent",
    additive: false,
    count: false,
    tip: "Conversions divided by clicks.",
    fmt: (v) => pct(v),
    short: (v) => pct(v),
    axis: (v) => pct(v, 1),
  },
};

export const HEADLINE: MetricKey[] = ["cost", "conversions_value", "conversions", "roas", "cost_per_conversion"];
export const SECONDARY: MetricKey[] = ["clicks", "impressions", "ctr", "avg_cpc", "conversion_rate"];

type Row = Record<string, unknown>;

export interface Sums {
  impressions: number;
  clicks: number;
  cost: number;
  conversions: number;
  conversions_value: number;
}

export function emptySums(): Sums {
  return { impressions: 0, clicks: 0, cost: 0, conversions: 0, conversions_value: 0 };
}

export function addRow(s: Sums, r: Row): Sums {
  s.impressions += toNum(r.impressions as Value) ?? 0;
  s.clicks += toNum(r.clicks as Value) ?? 0;
  s.cost += toNum(r.cost as Value) ?? 0;
  s.conversions += toNum(r.conversions as Value) ?? 0;
  s.conversions_value += toNum(r.conversions_value as Value) ?? 0;
  return s;
}

const div = (a: number, b: number) => (b ? a / b : null);

/** Any metric from summed base values, so combined accounts are never averaged averages. */
export function metricOf(s: Sums, key: MetricKey): number | null {
  switch (key) {
    case "roas":
      return div(s.conversions_value, s.cost);
    case "cost_per_conversion":
      return div(s.cost, s.conversions);
    case "ctr":
      return div(s.clicks, s.impressions);
    case "avg_cpc":
      return div(s.cost, s.clicks);
    case "conversion_rate":
      return div(s.conversions, s.clicks);
    default:
      return s[key];
  }
}

export function groupSums(rows: Row[], key: (r: Row) => string): Map<string, Sums> {
  const out = new Map<string, Sums>();
  for (const r of rows) {
    const k = key(r);
    out.set(k, addRow(out.get(k) ?? emptySums(), r));
  }
  return out;
}
