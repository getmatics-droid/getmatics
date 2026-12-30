"use client";

/*
 * Advertising: campaigns, ad groups, keywords, search terms, ads, and (when synced)
 * products and asset groups. One page per level, same frame: metric cards with the
 * comparison period, two charts, and a filterable table with totals and CSV export.
 *
 * Only real synced data is shown. Things the mockups had that we cannot back with data
 * are left out on purpose: AI search-intent classification, AI "potential negatives",
 * product categories, and anything revenue (needs Shopify).
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, Envelope, Facets, MetricRow } from "@/lib/api";
import { addDays, fmtDay, iso, parseDay, titleCase, toNum, Value } from "@/lib/format";
import { MetricKey, METRICS } from "@/lib/metrics";
import { ADV_LEVELS, AdvLevel } from "@/lib/modules";
import { colorMap, METRIC_COLOR, OTHER } from "@/lib/palette";
import { bucketLabel, bucketTooltip, Compare, COMPARE_LABEL, comparisonRange, granularityFor, seriesOf } from "@/lib/periods";
import { handleError } from "@/lib/session";
import { ChartCard, ColumnChart, countChange, CsvTable, Donut, downloadCsv, HBars, Legend, LineChart, Slice, Spark, StatCard, useToggleSet } from "@/components/viz";
import { IconAlert, IconBan, IconCalendar, IconBars, IconCampaigns, IconCheckCircle, IconChevronDown, IconColumns, IconDownload, IconLayers, IconMoney, IconSearch, IconTarget, IconWallet } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { usePlan } from "@/lib/plan";
import { Note } from "@/components/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { Popover } from "@/components/Popover";
import { workspaceHref } from "@/components/AppShell";
import { IntelligenceSummary } from "./Summary";
import { campaignKey, StatusChip } from "./Dashboard";

type Env = Envelope<MetricRow, Record<string, Value>>;
type View = "all" | "converting" | "none";

interface LevelDef {
  noun: string;
  plural: string;
  name: (r: MetricRow) => string;
  sub?: (r: MetricRow) => string;
  /** The backend filters names for these levels; others filter the loaded rows. */
  serverSearch: boolean;
  trendLevel?: "campaign" | "ad_group" | "keyword" | "search_term" | "product";
  extraCols: ("campaign" | "status" | "match_type" | "ad_group" | "quality_score" | "ad_type")[];
}

const DEFS: Record<AdvLevel, LevelDef> = {
  campaigns: { noun: "campaign", plural: "campaigns", name: (r) => String(r.campaign ?? r.campaign_id), sub: (r) => (r.channel ? titleCase(String(r.channel)) : ""), serverSearch: true, trendLevel: "campaign", extraCols: ["status"] },
  ad_groups: { noun: "ad group", plural: "ad groups", name: (r) => String(r.ad_group ?? r.ad_group_id), serverSearch: false, trendLevel: "ad_group", extraCols: ["campaign", "status"] },
  keywords: { noun: "keyword", plural: "keywords", name: (r) => String(r.keyword ?? r.criterion_id ?? "—"), sub: (r) => String(r.ad_group ?? ""), serverSearch: false, trendLevel: "keyword", extraCols: ["match_type", "campaign", "status", "quality_score"] },
  search_terms: { noun: "search term", plural: "search terms", name: (r) => String(r.search_term ?? "—"), sub: (r) => String(r.ad_group ?? ""), serverSearch: true, trendLevel: "search_term", extraCols: ["match_type", "campaign"] },
  ads: { noun: "ad", plural: "ads", name: (r) => adHeadline(r), sub: (r) => String(r.ad_group ?? ""), serverSearch: false, trendLevel: "campaign", extraCols: ["ad_type", "campaign", "status"] },
  products: { noun: "product", plural: "products", name: (r) => String(r.product_title ?? r.product_item_id ?? "—"), sub: (r) => String(r.product_brand ?? ""), serverSearch: true, trendLevel: "product", extraCols: ["campaign"] },
  asset_groups: { noun: "asset group", plural: "asset groups", name: (r) => String(r.asset_group ?? r.asset_group_id), serverSearch: false, trendLevel: "campaign", extraCols: ["campaign", "status"] },
};

function adHeadline(r: MetricRow): string {
  try {
    const h = JSON.parse(String(r.headlines ?? "[]"));
    if (Array.isArray(h) && h.length) return String(typeof h[0] === "object" ? h[0].text ?? "" : h[0]);
  } catch {
    /* not JSON */
  }
  return `Ad ${r.ad_id ?? ""}`.trim();
}

const MATCH_LABEL: Record<string, string> = { EXACT: "Exact", PHRASE: "Phrase", BROAD: "Broad", NEAR_EXACT: "Close variant (exact)", NEAR_PHRASE: "Close variant (phrase)", UNKNOWN: "Other" };
const MATCH_ORDER = ["BROAD", "PHRASE", "EXACT", "NEAR_EXACT", "NEAR_PHRASE", "UNKNOWN"];

const BASE_COLS: MetricKey[] = ["cost", "clicks", "ctr", "conversions", "cost_per_conversion", "conversions_value", "roas"];
const OPTIONAL_COLS: MetricKey[] = ["impressions", "avg_cpc", "conversion_rate"];

function chg(cur: Value, prev: Value) {
  const c = toNum(cur);
  const p = toNum(prev);
  if (c === null) return null;
  return { current: c, previous: p, change: p === null ? null : c - p, change_pct: p ? Math.round(((c - p) / Math.abs(p)) * 1000) / 10 : null };
}

function MatchChip({ m }: { m: unknown }) {
  const k = String(m ?? "UNKNOWN");
  const colors = colorMap(MATCH_ORDER);
  const c = colors.get(k) ?? OTHER;
  return (
    <span className="match-chip" style={{ background: `color-mix(in srgb, ${c} 14%, transparent)`, color: "var(--ink-2)" }}>
      {MATCH_LABEL[k] ?? titleCase(k)}
    </span>
  );
}

/** Spend as bars and conversions as a line, as two plots on one time axis (never two y-axes). */
function SpendAndConversions({ labels, spend, conv, currency, g, big, onPick }: { labels: string[]; spend: (number | null)[]; conv: (number | null)[]; currency: string | null; g: ReturnType<typeof granularityFor>; big: boolean; onPick?: () => void }) {
  const [hidden, toggle] = useToggleSet();
  return (
    <>
      <Legend
        items={[
          { key: "cost", label: "Spend", color: METRIC_COLOR.cost },
          { key: "conversions", label: "Conversions", color: METRIC_COLOR.conversions },
        ]}
        hidden={hidden}
        onToggle={toggle}
      />
      {!hidden.has("cost") && (
        <>
          <div className="multiple-label">Spend</div>
          <ColumnChart labels={labels} values={spend} color={METRIC_COLOR.cost} format={(v) => METRICS.cost.fmt(v, currency)} axisFormat={(v) => METRICS.cost.axis(v, currency)} labelFormat={hidden.has("conversions") ? bucketLabel(g) : () => ""} tooltipLabel={bucketTooltip(g)} highlight="none" height={big ? 260 : hidden.has("conversions") ? 220 : 130} onPick={onPick} />
        </>
      )}
      {!hidden.has("conversions") && (
        <>
          <div className="multiple-label">Conversions</div>
          <LineChart labels={labels} series={[{ key: "conv", label: "Conversions", color: METRIC_COLOR.conversions, values: conv }]} format={(v) => METRICS.conversions.fmt(v, currency)} axisFormat={(v) => METRICS.conversions.axis(v, currency)} labelFormat={bucketLabel(g)} tooltipLabel={bucketTooltip(g)} height={big ? 240 : hidden.has("cost") ? 220 : 120} onPick={onPick} />
        </>
      )}
      {hidden.size === 2 && <p className="small muted">Pick a series in the legend to show it.</p>}
    </>
  );
}

export function Advertising({
  workspaceId,
  range,
  setRange,
  account,
  compare,
  level,
  available,
  campaign,
  setCampaign,
  head,
  canExport,
  platform = "",
}: {
  /** "" all ad platforms, or "google_ads" / "meta_ads". */
  platform?: string;
  workspaceId: string;
  range: Range;
  setRange: (r: Range) => void;
  account: string;
  compare: Compare;
  level: AdvLevel;
  available: AdvLevel[];
  campaign: string;
  setCampaign: (c: string) => void;
  head: ReactNode;
  canExport: boolean;
}) {
  const router = useRouter();
  // Meta calls ad groups "ad sets".
  const def = platform === "meta_ads" && level === "ad_groups" ? { ...DEFS.ad_groups, noun: "ad set", plural: "ad sets" } : DEFS[level];
  const plat = platform || undefined;
  const g = granularityFor(range);
  const prevRange = comparisonRange(range, compare);
  const { full } = usePlan().plan;
  const [campAccount, campId] = campaign ? campaign.split("~") : ["", ""];
  const acct = campAccount || account || undefined;

  // ---------- page data: cards and charts ----------
  const [page, setPage] = useState<{ key: string; cur: Env; prev: Env | null; trend: Env; campaigns: Env; split: Env | null; lastActivity: string | null } | null>(null);
  const [pageError, setPageError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const pageKey = JSON.stringify([level, range.start, range.end, acct, campaign, compare, plat]);
  const latestPage = useRef("");
  useEffect(() => {
    latestPage.current = pageKey;
    const base = { start: range.start, end: range.end, account: acct, platform: plat };
    const withCamp = { ...base, campaign_id: campId || undefined };
    const get = (path: string, params: Record<string, string | undefined>) => api.metrics<Env>(workspaceId, path, params as never);
    Promise.all([
      get(`rank/${level}`, { ...withCamp, limit: "200", sort_by: level === "keywords" || level === "search_terms" ? "conversions" : "cost" }),
      // Days before the last 30 are part of Pro.
      full ? get(`rank/${level}`, { ...prevRange, account: acct, platform: plat, campaign_id: campId || undefined, limit: "1" }) : Promise.resolve(null),
      get("trend", { ...withCamp, granularity: g, level: def.trendLevel ?? "campaign" }),
      get("rank/campaigns", { ...base, limit: "50" }),
      level === "campaigns" ? get("trend", { ...base, granularity: g, split: "campaign" }) : Promise.resolve(null),
    ])
      .then(async ([cur, prev, trend, campaigns, split]) => {
        // An empty period says where the latest activity is (campaigns may be paused).
        const lastActivity = (campaigns.total_rows ?? campaigns.results.length) === 0 ? ((await get("summary", base).catch(() => null))?.last_activity ?? null) : null;
        if (latestPage.current !== pageKey) return;
        setPage({ key: pageKey, cur, prev, trend, campaigns, split, lastActivity });
        setPageError(null);
      })
      .catch((err) => latestPage.current === pageKey && setPageError(handleError(err, "Could not load this page.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, pageKey, g, retry]);

  // ---------- table data ----------
  const [view, setView] = useState<View>("all");
  const [sort, setSort] = useState<{ by: MetricKey; desc: boolean }>({ by: "cost", desc: true });
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [limit, setLimit] = useState(50);
  const [matchType, setMatchType] = useState("");
  const [status, setStatus] = useState("");
  const [channel, setChannel] = useState("");
  const [extra, setExtra] = useState<Set<MetricKey>>(new Set());
  const [table, setTable] = useState<Env | null>(null);
  const [tableLoading, setTableLoading] = useState(true);
  const [tableError, setTableError] = useState<string | null>(null);
  const latestTable = useRef("");

  useEffect(() => {
    setView("all");
    setQuery("");
    setMatchType("");
    setStatus("");
    setChannel("");
    setLimit(50);
  }, [level]);
  useEffect(() => {
    const t = setTimeout(() => setDebounced(query.trim()), 300);
    return () => clearTimeout(t);
  }, [query]);
  useEffect(() => {
    const key = JSON.stringify([level, sort, debounced, limit, view, range.start, range.end, acct, campaign, status, channel, plat]);
    latestTable.current = key;
    setTableLoading(true);
    api
      .metrics<Env>(workspaceId, `rank/${level}`, {
        start: range.start,
        end: range.end,
        account: acct,
        platform: plat,
        campaign_id: campId || undefined,
        sort_by: sort.by,
        order: sort.desc ? "desc" : "asc",
        limit: String(limit),
        name_contains: def.serverSearch && debounced ? debounced : undefined,
        zero_conversions: view === "none" ? "true" : undefined,
        status: level === "campaigns" && status ? status : undefined,
        channel: channel || undefined,
      })
      .then((e) => {
        if (latestTable.current !== key) return;
        setTable(e);
        setTableError(null);
      })
      .catch((err) => latestTable.current === key && setTableError(handleError(err, "Could not load this list.")))
      .finally(() => latestTable.current === key && setTableLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, level, sort, debounced, limit, view, range.start, range.end, acct, campaign, status, channel, plat]);

  const campaignRows = page?.campaigns.results ?? [];
  const colors = useMemo(() => colorMap(campaignRows.map(campaignKey)), [campaignRows]);

  // ---------- states ----------
  if (!page && pageError) {
    return (
      <>
        {head}
        <ErrorState title="Could not load this page" message={pageError} onRetry={() => setRetry((n) => n + 1)} />
      </>
    );
  }
  if (!page) {
    return (
      <>
        {head}
        <AdvTabs workspaceId={workspaceId} level={level} available={available} campaign={campaign} />
        <LoadingState variant="page" label={`Loading ${def.plural}`} />
      </>
    );
  }

  const { cur, prev } = page;
  const currency = cur.currency;
  const T = (cur.totals ?? {}) as Record<string, Value>;
  const P = (prev?.totals ?? {}) as Record<string, Value>;
  const facets: Facets | undefined = cur.facets;
  const prevFacets: Facets | undefined = prev?.facets;
  const total = cur.total_rows ?? cur.results.length;
  const compareLabel = COMPARE_LABEL[compare];
  const stale = page.key !== pageKey;
  const totalSpend = toNum(T.cost) ?? 0;
  const ncCost = toNum(facets?.non_converting_cost ?? null);
  const label = def.plural.charAt(0).toUpperCase() + def.plural.slice(1);

  // ---------- cards ----------
  const noCompare = full ? undefined : <span>in this period</span>;
  const money = (k: MetricKey, i: number, hero = false, labelText?: string, icon?: ReactNode) => (
    <StatCard
      key={`${k}${i}`}
      hero={hero}
      icon={icon ?? (k === "cost" ? <IconWallet /> : k === "conversions_value" ? <IconMoney /> : k === "conversions" ? <IconTarget /> : <IconBars />)}
      label={labelText ?? (k === "cost" ? "Ad spend" : k === "conversions_value" ? "Conversion value" : METRICS[k].label)}
      value={METRICS[k].fmt(T[k], currency)}
      change={chg(T[k], P[k])}
      def={METRICS[k]}
      currency={currency}
      color={METRIC_COLOR[k]}
      compareLabel={compareLabel}
      sub={noCompare}
      tip={METRICS[k].tip}
    />
  );
  const countCard = (labelText: string, cur: number, prevN: number | null | undefined, icon: ReactNode, hero = false, color = "var(--c-growth)") => (
    <StatCard key={labelText} hero={hero} icon={icon} label={labelText} value={cur.toLocaleString()} change={countChange(cur, prevN)} def={{ ...METRICS.clicks, direction: "neutral", count: true, fmt: (v) => String(v ?? "—") }} currency={null} color={color} compareLabel={compareLabel} sub={noCompare} tip={`${labelText} with impressions or spend in the period.`} />
  );
  const nonConverting = (
    <StatCard
      key="nc"
      icon={<IconBan />}
      label="Spend without conversions"
      value={ncCost === null ? "—" : METRICS.cost.fmt(ncCost, currency)}
      color="var(--c-decline)"
      compareLabel={compareLabel}
      sub={<span>{ncCost !== null && totalSpend > 0 ? `${Math.round((ncCost / totalSpend) * 100)}% of ${def.noun} spend · ${facets?.non_converting ?? 0} ${def.plural}` : ncCost === null ? "Mixed currencies" : "No spend"}</span>}
      tip={`Spend on ${def.plural} that had no platform-reported conversions in the period. Review before pausing: conversions can arrive up to the conversion window later.`}
    />
  );
  let cards: ReactNode[];
  if (level === "campaigns") cards = [money("cost", 0, true), money("conversions_value", 1), money("conversions", 2), money("roas", 3)];
  else if (level === "keywords" || level === "search_terms")
    cards = [
      countCard(`Total ${def.plural}`, total, prev?.total_rows ?? null, <IconSearch />, true),
      countCard(`Converting ${def.plural}`, facets?.converting ?? 0, prevFacets?.converting ?? null, <IconCheckCircle />, false, "var(--c-growth)"),
      nonConverting,
      level === "keywords" ? money("avg_cpc", 3, false, "Avg. cost per click") : money("cost_per_conversion", 3, false, "Cost / conversion"),
    ];
  else cards = [countCard(`Total ${def.plural}`, total, prev?.total_rows ?? null, <IconLayers />, true), money("conversions", 1), money("cost", 2), money("roas", 3)];

  // ---------- charts ----------
  const trendRows = page.trend.results as Record<string, unknown>[];
  const sp = seriesOf(trendRows, range.start, range.end, g, "cost");
  const cv = seriesOf(trendRows, range.start, range.end, g, "conversions");
  const spendSlices: Slice[] = (() => {
    const head = campaignRows.slice(0, 5).map((r) => ({ key: campaignKey(r), label: String(r.campaign ?? r.campaign_id), value: toNum(r.cost) ?? 0, display: METRICS.cost.fmt(r.cost, r.currency), color: colors.get(campaignKey(r))! }));
    const rest = campaignRows.slice(5);
    if (rest.length) {
      const v = rest.reduce((a, r) => a + (toNum(r.cost) ?? 0), 0);
      head.push({ key: "other", label: `${rest.length} other campaigns`, value: v, display: METRICS.cost.fmt(v, currency), color: OTHER });
    }
    return head;
  })();
  const campTotal = campaignRows.reduce((a, r) => a + (toNum(r.cost) ?? 0), 0);
  const pickCampaign = (k: string) => {
    const r = campaignRows.find((c) => campaignKey(c) === k);
    if (r) setCampaign(`${r.account}~${r.campaign_id}`);
  };
  const matchColors = colorMap(MATCH_ORDER);
  const byMatch = Object.entries(facets?.by_match_type ?? {}).sort((a, b) => MATCH_ORDER.indexOf(a[0]) - MATCH_ORDER.indexOf(b[0]));

  const trendCard = (
    <ChartCard
      key="trend"
      title={level === "search_terms" ? "Search term performance" : level === "campaigns" ? "Spend & conversions" : `${titleCase(def.noun)} performance trend`}
      subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} by ${g}${level === "search_terms" ? " · terms Google reports only" : ""}`}
      csv={() => ({ headers: ["Period", "Spend", "Conversions"], rows: sp.labels.map((l, i) => [l, sp.values[i], cv.values[i]]) })}
      filename={`${level}-spend-conversions`}
    >
      {(big) => <SpendAndConversions labels={sp.labels} spend={sp.values} conv={cv.values} currency={currency} g={g} big={big} />}
    </ChartCard>
  );
  const campaignDonut = (
    <ChartCard key="donut" title="Spend by campaign" subtitle={campaign ? "Click another campaign to switch the filter" : "Click a campaign to filter this page"} csv={() => ({ headers: ["Campaign", "Spend"], rows: campaignRows.map((r) => [String(r.campaign ?? r.campaign_id), toNum(r.cost)]) })}>
      {(big) => (campaignRows.length ? <Donut items={spendSlices} center={METRICS.cost.short(campTotal, currency)} centerLabel="Total spend" size={big ? 300 : 176} onPick={pickCampaign} pickLabel="Filter this page" /> : <p className="small muted">No campaign spend in this period.</p>)}
    </ChartCard>
  );
  const matchDonut = (
    <ChartCard key="match" title={`Spend by match type`} subtitle={`${total.toLocaleString()} ${def.plural}`} csv={() => ({ headers: ["Match type", def.plural, "Spend", "Conversions"], rows: byMatch.map(([m, b]) => [MATCH_LABEL[m] ?? m, b.count, toNum(b.cost), toNum(b.conversions)]) })}>
      {(big) =>
        byMatch.length ? (
          <Donut
            items={byMatch.map(([m, b]) => ({ key: m, label: MATCH_LABEL[m] ?? titleCase(m), value: toNum(b.cost) ?? 0, display: METRICS.cost.fmt(b.cost, currency), color: matchColors.get(m) ?? OTHER, sub: `${b.count} ${b.count === 1 ? def.noun : def.plural} · ${METRICS.conversions.short(b.conversions, currency)} conv.` }))}
            center={total.toLocaleString()}
            centerLabel={label}
            size={big ? 300 : 176}
            onPick={(m) => setMatchType(m)}
            pickLabel="Filter the table"
          />
        ) : (
          <p className="small muted">No {def.plural} in this period.</p>
        )
      }
    </ChartCard>
  );
  const topBy = (k: MetricKey, title: string) => {
    // The same keyword or product can run in several campaigns: add them up by name.
    const byName = new Map<string, MetricRow>();
    for (const r of cur.results) {
      const n = def.name(r);
      const prevRow = byName.get(n);
      byName.set(n, prevRow ? { ...prevRow, [k]: (toNum(prevRow[k]) ?? 0) + (toNum(r[k]) ?? 0), cost: (toNum(prevRow.cost) ?? 0) + (toNum(r.cost) ?? 0) } : r);
    }
    const rows = [...byName.values()].filter((r) => (toNum(r[k]) ?? 0) > 0).sort((a, b) => (toNum(b[k]) ?? 0) - (toNum(a[k]) ?? 0)).slice(0, 6);
    return (
      <ChartCard key="top" title={title} csv={() => ({ headers: [titleCase(def.noun), METRICS[k].label], rows: rows.map((r) => [def.name(r), toNum(r[k])]) })}>
        {() =>
          rows.length ? (
            <HBars color={METRIC_COLOR[k]} items={rows.map((r, i) => ({ key: String(i), label: def.name(r), value: toNum(r[k]), display: METRICS[k].fmt(r[k], r.currency), title: `${def.name(r)} · ${METRICS[k].label} ${METRICS[k].fmt(r[k], r.currency)} · Spend ${METRICS.cost.fmt(r.cost, r.currency)}` }))} onPick={(key) => setQuery(def.name(rows[Number(key)]))} />
          ) : (
            <p className="small muted">No {def.plural} with {METRICS[k].label.toLowerCase()} in this period.</p>
          )
        }
      </ChartCard>
    );
  };
  let charts: [ReactNode, ReactNode];
  if (level === "keywords") charts = [matchDonut, topBy("conversions", "Top converting keywords")];
  else if (level === "search_terms") charts = [matchDonut, trendCard];
  else if (level === "products") charts = [topBy("conversions_value", "Top products by conversion value"), campaignDonut];
  else charts = [trendCard, campaignDonut];

  // ---------- table ----------
  const rows0 = table?.results ?? [];
  let rows = rows0;
  if (!def.serverSearch && query) rows = rows.filter((r) => `${def.name(r)} ${def.sub?.(r) ?? ""} ${r.campaign ?? ""}`.toLowerCase().includes(query.toLowerCase()));
  if (view === "converting") rows = rows.filter((r) => (toNum(r.conversions) ?? 0) > 0);
  if (matchType) rows = rows.filter((r) => String(r.match_type ?? "UNKNOWN") === matchType);
  if (status && level !== "campaigns") rows = rows.filter((r) => String(r.status ?? "") === status);
  const cols: MetricKey[] = [...BASE_COLS.slice(0, 1), ...OPTIONAL_COLS.filter((k) => k === "impressions" && extra.has(k)), ...BASE_COLS.slice(1, 3), ...OPTIONAL_COLS.filter((k) => k === "avg_cpc" && extra.has(k)), BASE_COLS[3], ...OPTIONAL_COLS.filter((k) => k === "conversion_rate" && extra.has(k)), ...BASE_COLS.slice(4)];
  const extraCols = def.extraCols.filter((c) => !(c === "campaign" && campaign));
  const statuses = Object.keys(facets?.by_status ?? {});
  const channels = [...new Set(campaignRows.map((r) => String(r.channel ?? "")).filter(Boolean))];
  const clientFiltered = rows.length !== rows0.length;
  const multiCurrency = !currency;

  function header(k: MetricKey) {
    const active = sort.by === k;
    return (
      <th key={k} className="num sortable" aria-sort={active ? (sort.desc ? "descending" : "ascending") : undefined} onClick={() => setSort(active ? { by: k, desc: !sort.desc } : { by: k, desc: METRICS[k].direction !== "down" })} title={METRICS[k].tip}>
        {k === "cost_per_conversion" && (level === "keywords" || level === "search_terms") ? "CPA" : METRICS[k].label}
        {active && <IconChevronDown size={12} style={{ marginLeft: 3, verticalAlign: -1, transform: sort.desc ? undefined : "rotate(180deg)" }} />}
      </th>
    );
  }
  const EXTRA_HEAD: Record<string, string> = { campaign: "Campaign", status: "Status", match_type: "Match type", ad_group: "Ad group", quality_score: "Quality score", ad_type: "Type" };
  const extraCell = (c: string, r: MetricRow) => {
    if (c === "status") return <StatusChip status={r.status} />;
    if (c === "match_type") return <MatchChip m={r.match_type} />;
    if (c === "campaign")
      return (
        <span className="row" style={{ gap: 8 }}>
          <span className="dot-key" style={{ background: colors.get(campaignKey(r)) ?? OTHER, width: 8, height: 8 }} />
          <span className="truncate" style={{ maxWidth: 200 }}>
            {String(r.campaign ?? r.campaign_id ?? "—")}
          </span>
        </span>
      );
    if (c === "quality_score") return r.quality_score === null || r.quality_score === undefined ? <span className="muted" title="Google gives no Quality Score for this keyword">—</span> : `${r.quality_score}/10`;
    if (c === "ad_type") return titleCase(String(r.ad_type ?? "—").replace(/_AD$/, ""));
    return String(r[c] ?? "—");
  };
  const csv = (): CsvTable => ({
    headers: [titleCase(def.noun), ...(def.sub ? ["Detail"] : []), ...extraCols.map((c) => EXTRA_HEAD[c]), "Account", "Currency", ...cols.map((k) => METRICS[k].label)],
    rows: rows.map((r) => [def.name(r), ...(def.sub ? [def.sub(r)] : []), ...extraCols.map((c) => (c === "campaign" ? String(r.campaign ?? "") : String(r[c] ?? ""))), r.account, r.currency, ...cols.map((k) => toNum(r[k]))]),
  });
  const sparkFor = (r: MetricRow) => (page.split ? seriesOf(page.split.results as Record<string, unknown>[], range.start, range.end, g, "cost", (x) => x.account === r.account && String(x.campaign_id) === String(r.campaign_id)).values : null);
  const filteredName = campaign ? String(campaignRows.find((r) => `${r.account}~${r.campaign_id}` === campaign)?.campaign ?? "one campaign") : null;

  return (
    <>
      {head}
      <AdvTabs workspaceId={workspaceId} level={level} available={available} campaign={campaign} />
      <div className={`stack ${stale ? "stale" : ""}`}>
        {campaign && (
          <Note tone="neutral" icon={<IconCampaigns />} title={`Filtered to ${filteredName}`} action={<button className="btn btn-secondary btn-sm" onClick={() => setCampaign("")}>Show all campaigns</button>}>
            Cards, charts and the table show this campaign only.
          </Note>
        )}
        {page.lastActivity && (
          <Note
            tone="neutral"
            icon={<IconCalendar />}
            title="No ad activity in this period"
            action={full &&
              <button className="btn btn-primary btn-sm" onClick={() => setRange({ preset: "custom", start: iso(addDays(parseDay(page.lastActivity!), -364)), end: page.lastActivity! })}>
                Show the 12 months up to {fmtDay(page.lastActivity)}
              </button>
            }
          >
            The latest day with spend or impressions is {fmtDay(page.lastActivity, true)}. Campaigns may be paused.
          </Note>
        )}
        {cur.warnings.map((w) => (
          <Note key={w} icon={<IconAlert />}>
            {w}
          </Note>
        ))}
        {!campaign && <IntelligenceSummary workspaceId={workspaceId} page="advertising" range={range} account={account} platform={platform} />}
        <div className="stat-grid">{cards}</div>
        <div className="grid-12">
          <div className="span-7">{charts[0]}</div>
          <div className="span-5">{charts[1]}</div>
        </div>

        <section className={`card ${tableLoading && table ? "stale" : ""}`} style={{ overflow: "hidden" }}>
          <div className="card-head" style={{ paddingBottom: 4 }}>
            <h2>{level === "campaigns" ? "Campaign performance" : label}</h2>
          </div>
          <div className="view-tabs" role="group" aria-label="Show">
            <button aria-pressed={view === "all"} onClick={() => setView("all")}>
              All {def.plural} ({total.toLocaleString()})
            </button>
            <button aria-pressed={view === "converting"} onClick={() => setView("converting")}>
              Converting ({(facets?.converting ?? 0).toLocaleString()})
            </button>
            <button aria-pressed={view === "none"} onClick={() => setView("none")}>
              No conversions ({(facets?.non_converting ?? 0).toLocaleString()})
            </button>
          </div>
          <div className="filters">
            <div className="search-input">
              <IconSearch />
              <input className="input" placeholder={`Search ${def.plural}…`} value={query} onChange={(e) => setQuery(e.target.value)} aria-label={`Search ${def.plural}`} />
            </div>
            {level !== "campaigns" && campaignRows.length > 1 && (
              <select className="select" aria-label="Campaign" value={campaign} onChange={(e) => setCampaign(e.target.value)}>
                <option value="">Campaign: All</option>
                {campaignRows.map((r) => (
                  <option key={campaignKey(r)} value={`${r.account}~${r.campaign_id}`}>
                    {String(r.campaign ?? r.campaign_id)}
                  </option>
                ))}
              </select>
            )}
            {(level === "keywords" || level === "search_terms") && byMatch.length > 0 && (
              <select className="select" aria-label="Match type" value={matchType} onChange={(e) => setMatchType(e.target.value)}>
                <option value="">Match type: All</option>
                {byMatch.map(([m]) => (
                  <option key={m} value={m}>
                    {MATCH_LABEL[m] ?? titleCase(m)}
                  </option>
                ))}
              </select>
            )}
            {statuses.length > 0 && (
              <select className="select" aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
                <option value="">Status: All</option>
                {statuses.map((s) => (
                  <option key={s} value={s}>
                    {titleCase(s)}
                  </option>
                ))}
              </select>
            )}
            {level === "campaigns" && channels.length > 1 && (
              <select className="select" aria-label="Campaign type" value={channel} onChange={(e) => setChannel(e.target.value)}>
                <option value="">Campaign type: All</option>
                {channels.map((c) => (
                  <option key={c} value={c}>
                    {titleCase(c)}
                  </option>
                ))}
              </select>
            )}
            <span className="grow" />
            <Popover
              trigger={(open, toggle) => (
                <button className="btn btn-secondary btn-sm" aria-expanded={open} onClick={toggle}>
                  <IconColumns /> Columns
                </button>
              )}
            >
              {() => (
                <div style={{ minWidth: 200, padding: 4 }}>
                  <div className="menu-head">Extra columns</div>
                  {OPTIONAL_COLS.map((k) => (
                    <label key={k} className="menu-item" style={{ cursor: "pointer" }}>
                      <input
                        type="checkbox"
                        checked={extra.has(k)}
                        onChange={() =>
                          setExtra((s) => {
                            const n = new Set(s);
                            if (n.has(k)) n.delete(k);
                            else n.add(k);
                            return n;
                          })
                        }
                      />
                      {METRICS[k].label}
                    </label>
                  ))}
                </div>
              )}
            </Popover>
            {canExport && (
              <button className="btn btn-secondary btn-sm" onClick={() => downloadCsv(`${level}-${range.start}-${range.end}`, csv())} disabled={!rows.length}>
                <IconDownload /> Export
              </button>
            )}
          </div>
          {tableError && <div style={{ padding: "0 20px 16px" }}><ErrorState title="Couldn't load this list" message={tableError} onRetry={() => setLimit((l) => l)} /></div>}
          {!table ? (
            <div style={{ padding: 20 }}>
              <LoadingState variant="table" label="Loading the table" />
            </div>
          ) : rows.length === 0 ? (
            <EmptyState title="Nothing here for this period">
              {query || matchType || status || channel ? "No rows match these filters." : view === "converting" ? `No ${def.plural} had conversions in this period.` : view === "none" ? `Every ${def.noun} with spend had conversions.` : `No ${def.plural} had impressions or spend in this period.`}
            </EmptyState>
          ) : (
            <div className="table-wrap scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th>{titleCase(def.noun)}</th>
                    {extraCols.map((c) => (
                      <th key={c} className={c === "quality_score" ? "num" : ""}>
                        {EXTRA_HEAD[c]}
                      </th>
                    ))}
                    {cols.map(header)}
                    {level === "campaigns" && <th className="hide-sm" aria-label="Spend trend" />}
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r, i) => {
                    const sub = def.sub?.(r);
                    const clickable = level === "campaigns";
                    return (
                      <tr
                        key={i}
                        style={clickable ? { cursor: "pointer" } : undefined}
                        title={clickable ? "Open this campaign's ad groups" : undefined}
                        onClick={clickable ? () => router.push(workspaceHref(workspaceId, "campaigns", `&level=ad_groups&campaign=${encodeURIComponent(`${r.account}~${r.campaign_id}`)}`)) : undefined}
                      >
                        <td className="name" title={def.name(r)}>
                          <span className="row" style={{ gap: 10 }}>
                            {level === "campaigns" && <span className="dot-key" style={{ background: colors.get(campaignKey(r)) ?? OTHER }} />}
                            <span className="grow">
                              <span className="truncate" style={{ display: "block", maxWidth: 320, fontWeight: 500 }}>
                                {def.name(r)}
                              </span>
                              {(sub || multiCurrency) && <span className="cell-sub truncate" style={{ maxWidth: 320 }}>{[sub, multiCurrency ? r.currency : null].filter(Boolean).join(" · ")}</span>}
                            </span>
                          </span>
                        </td>
                        {extraCols.map((c) => (
                          <td key={c} className={c === "quality_score" ? "num" : ""}>
                            {extraCell(c, r)}
                          </td>
                        ))}
                        {cols.map((k) => (
                          <td key={k} className="num">
                            {METRICS[k].fmt(r[k], r.currency)}
                          </td>
                        ))}
                        {level === "campaigns" && (
                          <td className="hide-sm">
                            <Spark values={sparkFor(r) ?? []} color={colors.get(campaignKey(r)) ?? OTHER} width={72} height={22} />
                          </td>
                        )}
                      </tr>
                    );
                  })}
                </tbody>
                {Boolean(table.totals) && !clientFiltered && !debounced && (
                  <tfoot>
                    <tr>
                      <td>
                        Total ({(table.total_rows ?? rows.length).toLocaleString()} {def.plural})
                      </td>
                      {extraCols.map((c) => (
                        <td key={c} />
                      ))}
                      {cols.map((k) => (
                        <td key={k} className="num">
                          {METRICS[k].fmt((table.totals as Record<string, Value>)[k], table.currency)}
                        </td>
                      ))}
                      {level === "campaigns" && <td className="hide-sm" />}
                    </tr>
                  </tfoot>
                )}
              </table>
            </div>
          )}
          {table && (rows0.length >= limit || clientFiltered) && (
            <div className="card-foot">
              <span className="xsmall muted">
                Showing {rows.length.toLocaleString()} of {(table.total_rows ?? rows0.length).toLocaleString()} {def.plural}
                {clientFiltered ? " (filters apply to the rows loaded)" : ""}
              </span>
              {rows0.length >= limit && (
                <button className="btn btn-secondary btn-sm" onClick={() => setLimit((l) => Math.min(l * 2, 200))} disabled={limit >= 200}>
                  {limit >= 200 ? "Showing the top 200" : "Show more"}
                </button>
              )}
            </div>
          )}
        </section>
        {multiCurrency && <span className="xsmall muted">Each row is in its account&apos;s currency; totals are not added together.</span>}
        <p className="xsmall muted">
          {platform === "meta_ads" ? "Meta" : platform === "google_ads" ? "Google" : "Platform"}-reported figures for {fmtDay(range.start, true)} – {fmtDay(range.end, true)}{full && `, compared with ${fmtDay(prevRange.start, true)} – ${fmtDay(prevRange.end, true)}`}. Conversion value is what the ad platform assigns to conversions, not verified sales.
        </p>
      </div>
    </>
  );
}

function AdvTabs({ workspaceId, level, available, campaign }: { workspaceId: string; level: AdvLevel; available: AdvLevel[]; campaign: string }) {
  const keep = campaign ? `&campaign=${encodeURIComponent(campaign)}` : "";
  return (
    <nav className="adv-tabs" aria-label="Advertising pages">
      {ADV_LEVELS.filter((l) => !l.conditional || available.includes(l.id)).map((l) => (
        <Link key={l.id} href={workspaceHref(workspaceId, "campaigns", `${l.id === "campaigns" ? "" : `&level=${l.id}`}${l.id === "campaigns" ? "" : keep}`)} aria-current={level === l.id ? "page" : undefined}>
          {l.label}
        </Link>
      ))}
    </nav>
  );
}
