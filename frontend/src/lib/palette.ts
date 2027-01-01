/*
 * Data colours (Get Matics visual identity, Dec 2026): colour lives in charts, key
 * metrics, progress and insights; surfaces stay white / light grey.
 *
 * Metric colours are semantic and fixed: spend is always orange, conversions purple,
 * clicks and visits (traffic) teal, conversion value green. "Revenue" blue is kept for
 * verified sales (Shopify), never for conversion value the platforms report. Profit is navy.
 *
 * SERIES is the categorical order for entities (campaigns, devices, match types),
 * validated with the dataviz skill's validator (light and dark, CVD-safe adjacent
 * pairs). Colour follows the entity, never its rank: callers pass a stable key.
 */
import type { MetricKey } from "./metrics";

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)"];
export const OTHER = "var(--s-other)";

export const METRIC_COLOR: Record<MetricKey, string> = {
  cost: "var(--c-spend)",
  conversions_value: "var(--c-growth)",
  conversions: "var(--c-conv)",
  roas: "var(--c-traffic)",
  cost_per_conversion: "var(--c-conv)",
  clicks: "var(--c-traffic)",
  impressions: "var(--c-traffic)",
  ctr: "var(--c-traffic)",
  avg_cpc: "var(--c-spend)",
  conversion_rate: "var(--c-conv)",
};

/** Stable colour per key: the same campaign keeps its colour as filters change. */
export function colorMap(keys: string[]): Map<string, string> {
  const out = new Map<string, string>();
  [...keys].forEach((k, i) => out.set(k, i < SERIES.length ? SERIES[i] : OTHER));
  return out;
}
