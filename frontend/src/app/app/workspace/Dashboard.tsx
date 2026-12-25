"use client";

/*
 * Overview: "Is my advertising turning into results, and what needs me?"
 *
 * Layout (Dec 2026 redesign): four metric cards, a performance trend with a metric
 * switch and the comparison period, spend by campaign, top insights, conversions by
 * day / hour and by device, and the campaign table. Every chart follows the page's date
 * range, comparison (previous period or previous year), account and campaign filters.
 *
 * Figures are Google-reported: conversion value is never called revenue, and a day
 * without imported data is a gap, never a zero.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, Change, Envelope, InsightRecord, Insights, MetricRow, Severity, SummaryRow } from "@/lib/api";
import { addDays, daysBetween, fmtDay, iso, parseDay, titleCase, toNum } from "@/lib/format";
import { groupSums, MetricKey, metricOf, METRICS } from "@/lib/metrics";
import { colorMap, METRIC_COLOR, OTHER } from "@/lib/palette";
import { bucketLabel, bucketTooltip, Compare, COMPARE_LABEL, comparisonRange, granularityFor, seriesOf } from "@/lib/periods";
import { handleError } from "@/lib/session";
import { ChartCard, ColumnChart, DeltaPill, Donut, Legend, LineChart, Slice, Spark, StatCard, useToggleSet } from "@/components/viz";
import { IconAlert, IconArrowRight, IconBars, IconCalendar, IconCheckCircle, IconCursor, IconInfo, IconMoney, IconSpark, IconTarget, IconWallet } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { Note, Segmented } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { workspaceHref } from "@/components/AppShell";
import { FixThisWeek } from "./FixThisWeek";
import { GoalProgressCard } from "./Goals";
import { useInsights } from "./Insights";
import { StoreStrip } from "./Sales";
import { IntelligenceSummary } from "./Summary";
import { WebsiteStrip } from "./Website";

type Totals = Record<string, Change>;
type TrendEnv = Envelope<MetricRow> & { granularity?: string };

interface Payload {
  key: string;
  summary: Envelope<SummaryRow, Totals>;
  trend: TrendEnv;
  prevTrend: TrendEnv;
  campaigns: Envelope<MetricRow>;
  split: TrendEnv;
  devices: Envelope<MetricRow>;
  weekdays: Envelope<MetricRow>;
  hours: Envelope<MetricRow>;
  placements: Envelope<MetricRow> | null;
}

export { granularityFor };

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const TREND_METRICS: MetricKey[] = ["conversions_value", "cost", "conversions", "roas", "clicks", "cost_per_conversion"];
const CARD_ICON: Partial<Record<MetricKey, ReactNode>> = {
  cost: <IconWallet />,
  conversions_value: <IconMoney />,
  conversions: <IconTarget />,
  roas: <IconBars />,
};

export const campaignKey = (r: { account?: unknown; campaign_id?: unknown }) => `${r.account}-${r.campaign_id}`;

const SEV_ORDER: Severity[] = ["critical", "warning", "opportunity", "info", "good", "none"];

function StatusChip({ status }: { status: unknown }) {
  if (!status) return <span className="muted">—</span>;
  const s = String(status).toLowerCase();
  return <span className={`status-chip ${s}`}>{titleCase(s)}</span>;
}
export { StatusChip };

function TopInsights({ workspaceId, insights }: { workspaceId: string; insights: Insights | null }) {
  const href = workspaceHref(workspaceId, "insights");
  const items: InsightRecord[] = insights && insights.status === "ok" ? [...insights.alerts, ...insights.recommendations] : [];
  const seen = new Set<string>();
  const top = items
    .filter((i) => i.severity !== "none" && !seen.has(i.id) && seen.add(i.id))
    .sort((a, b) => SEV_ORDER.indexOf(a.severity) - SEV_ORDER.indexOf(b.severity))
    .slice(0, 3);
  return (
    <section className="card" style={{ height: "100%" }}>
      <div className="card-head">
        <h2>
          <IconSpark size={18} style={{ color: "var(--accent)" }} /> Top insights
        </h2>
        <Link className="small" href={href}>
          See all insights <IconArrowRight size={14} style={{ verticalAlign: -2 }} />
        </Link>
      </div>
      <div className="card-body" style={{ paddingTop: 4 }}>
        {!insights ? (
          <p className="small muted">Checking what needs attention…</p>
        ) : top.length === 0 ? (
          <div className="row small muted" style={{ padding: "12px 0" }}>
            <IconCheckCircle style={{ color: "var(--c-growth)" }} />
            {insights.status === "ok" ? "Nothing needs attention in this period." : "Insights need one currency and some spend in this period."}
          </div>
        ) : (
          <div className="insight-rows">
            {top.map((i) => (
              <Link key={i.id} className="insight-row" href={href} title={i.why || i.detail}>
                <span className={`insight-icon ${i.severity}`}>{i.severity === "critical" || i.severity === "warning" ? <IconAlert size={18} /> : i.severity === "good" ? <IconCheckCircle size={18} /> : <IconInfo size={18} />}</span>
                <span className="grow">
                  <span style={{ display: "block", fontWeight: 600 }} className="truncate">
                    {i.title}
                  </span>
                  <span className="xsmall muted" style={{ display: "-webkit-box", WebkitLineClamp: 2, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                    {i.detail}
                  </span>
                </span>
                <IconArrowRight size={14} className="muted" />
              </Link>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

export function Dashboard({
  workspaceId,
  range,
  setRange,
  account,
  setAccount,
  compare,
  campaign,
  setCampaign,
  head,
  importing,
  canEditGoals = false,
  platform = "",
}: {
  canEditGoals?: boolean;
  /** "" all ad platforms, or "google_ads" / "meta_ads". */
  platform?: string;
  workspaceId: string;
  range: Range;
  setRange: (r: Range) => void;
  account: string;
  setAccount: (id: string) => void;
  compare: Compare;
  campaign: string;
  setCampaign: (c: string) => void;
  head: ReactNode;
  importing: boolean;
}) {
  const router = useRouter();
  const [data, setData] = useState<Payload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<MetricKey>("conversions_value");
  const [timeView, setTimeView] = useState<"day" | "hour">("day");
  const [splitView, setSplitView] = useState<"device" | "placement">("device");
  const [hiddenTrend, toggleTrend] = useToggleSet();
  const { data: insights } = useInsights(workspaceId, range, account, 0, false, platform);
  const latest = useRef("");
  const [retry, setRetry] = useState(0);

  const g = granularityFor(range);
  // campaign filter: "<customer id>~<campaign id>"
  const [campAccount, campId] = campaign ? campaign.split("~") : ["", ""];
  const key = `${range.start}|${range.end}|${account}|${compare}|${campaign}|${platform}`;
  const prevRange = comparisonRange(range, compare);

  useEffect(() => {
    latest.current = key;
    setLoading(true);
    const acct = campAccount || account || undefined;
    const plat = platform || undefined;
    const p = { start: range.start, end: range.end, account: acct, campaign_id: campId || undefined, platform: plat };
    const all = { start: range.start, end: range.end, account: acct, platform: plat };
    const prev = { ...comparisonRange(range, compare), account: acct, campaign_id: campId || undefined, platform: plat };
    const get = <E,>(path: string, params: Record<string, string | undefined>) => api.metrics<E>(workspaceId, path, params as never);
    Promise.all([
      get<Envelope<SummaryRow, Totals>>("summary", { ...p, compare }),
      get<TrendEnv>("trend", { ...p, granularity: g }),
      get<TrendEnv>("trend", { ...prev, granularity: g }),
      get<Envelope<MetricRow>>("rank/campaigns", { ...all, limit: "50" }),
      get<TrendEnv>("trend", { ...all, granularity: g, split: "campaign" }),
      get<Envelope<MetricRow>>("breakdown/device", p),
      get<Envelope<MetricRow>>("breakdown/day_of_week", p),
      get<Envelope<MetricRow>>("breakdown/hour", p),
      // Meta placements (Facebook, Instagram, ...): empty without Meta accounts.
      platform === "google_ads" ? Promise.resolve(null) : get<Envelope<MetricRow>>("breakdown/platform", p).catch(() => null),
    ])
      .then(([summary, trend, prevTrend, campaigns, split, devices, weekdays, hours, placements]) => {
        if (latest.current !== key) return; // a newer request owns the screen
        setData({ key, summary, trend, prevTrend, campaigns, split, devices, weekdays, hours, placements });
        setError(null);
      })
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load the overview.")))
      .finally(() => latest.current === key && setLoading(false));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, key, g, retry]);

  const def = METRICS[metric];
  const currency = data?.summary.currency ?? null;
  const totals = data?.summary.totals ?? null;
  const trendRows = (data?.trend.results ?? []) as Record<string, unknown>[];

  const series = useMemo(() => seriesOf(trendRows, range.start, range.end, g, metric), [trendRows, range, g, metric]);
  const prevSeries = useMemo(
    () => seriesOf((data?.prevTrend.results ?? []) as Record<string, unknown>[], prevRange.start, prevRange.end, g, metric),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data, prevRange.start, prevRange.end, g, metric],
  );
  const sparks = useMemo(() => {
    const out: Partial<Record<MetricKey, (number | null)[]>> = {};
    for (const k of ["cost", "conversions_value", "conversions", "roas"] as MetricKey[]) out[k] = seriesOf(trendRows, range.start, range.end, g, k).values;
    return out;
  }, [trendRows, range, g]);

  // ---------- states ----------
  if (!data && error) {
    return (
      <>
        {head}
        <ErrorState title="Could not load the overview" message={error} onRetry={() => setRetry((n) => n + 1)} />
      </>
    );
  }
  if (!data) {
    return (
      <>
        {head}
        <LoadingState variant="page" label="Loading the overview" />
      </>
    );
  }

  const s = data.summary;
  const mixedCurrency = !totals && s.results.length > 1;
  const noActivity = !totals && s.results.length === 0;
  const quality = s.data_quality;
  const notes: ReactNode[] = [];
  if (error) {
    notes.push(
      <Note key="err" tone="bad" icon={<IconAlert />} title="Couldn't refresh">
        These are the last numbers loaded. {error}
      </Note>,
    );
  }
  const missingDays = quality.warnings.some((w) => w.includes("missing"));
  if (importing || quality.status === "pending") {
    notes.push(
      <Note
        key="imp"
        tone="busy"
        icon={<IconInfo />}
        title="History is still importing"
        action={
          <Link className="btn btn-secondary btn-sm" href={workspaceHref(workspaceId, "data")}>
            View progress
          </Link>
        }
      >
        Numbers for older days may be incomplete until it finishes.
      </Note>,
    );
  } else if (missingDays) {
    notes.push(
      <Note
        key="miss"
        tone="neutral"
        icon={<IconInfo />}
        title="Some days in this period are not imported"
        action={
          <Link className="btn btn-secondary btn-sm" href={workspaceHref(workspaceId, "data")}>
            See coverage
          </Link>
        }
      >
        {quality.warnings.filter((w) => w.includes("missing")).join(" ")} Missing days are not counted as zero.
      </Note>,
    );
  }

  if (noActivity) {
    return (
      <>
        {head}
        <div className="stack">
          {notes}
          <section className="card">
            <div className="empty">
              <span className="icon-sq lg">
                <IconCalendar size={20} />
              </span>
              <h2>No ad activity in this period</h2>
              <p>
                {s.last_activity
                  ? `The latest day with spend or impressions is ${fmtDay(s.last_activity, true)}. Campaigns may be paused.`
                  : importing
                    ? "The first days are still importing. This fills in within a few minutes."
                    : "No campaign activity has been imported for these accounts."}
              </p>
              {s.last_activity && (
                <div className="row wrap" style={{ justifyContent: "center" }}>
                  <button className="btn btn-primary" onClick={() => setRange({ preset: "custom", start: iso(addDays(parseDay(s.last_activity!), -29)), end: s.last_activity! })}>
                    Show the 30 days up to {fmtDay(s.last_activity)} <IconArrowRight />
                  </button>
                  <button className="btn btn-secondary" onClick={() => setRange({ preset: "custom", start: iso(addDays(parseDay(s.last_activity!), -364)), end: s.last_activity! })}>
                    Last 12 months of activity
                  </button>
                </div>
              )}
            </div>
          </section>
        </div>
      </>
    );
  }

  if (mixedCurrency) {
    return (
      <>
        {head}
        <div className="stack">
          {notes}
          <Note tone="neutral" icon={<IconInfo />} title="These accounts use different currencies">
            Amounts can&apos;t be added together. Pick one account to see its overview.
          </Note>
          <section className="card">
            <div className="table-wrap">
              <table className="data">
                <thead>
                  <tr>
                    <th>Account</th>
                    <th className="num">Spend</th>
                    <th className="num">Conv. value</th>
                    <th className="num">Conversions</th>
                    <th className="num">ROAS</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {s.results.map((r) => {
                    const c = (k: string) => (r[k] as Change | undefined)?.current;
                    return (
                      <tr key={r.account}>
                        <td>
                          {r.account_name ?? r.account}
                          <span className="cell-sub tabular">
                            {r.account} · {r.currency}
                          </span>
                        </td>
                        <td className="num">{METRICS.cost.fmt(c("cost"), r.currency)}</td>
                        <td className="num">{METRICS.conversions_value.fmt(c("conversions_value"), r.currency)}</td>
                        <td className="num">{METRICS.conversions.fmt(c("conversions"), r.currency)}</td>
                        <td className="num">{METRICS.roas.fmt(c("roas"), r.currency)}</td>
                        <td className="num">
                          <button className="btn btn-secondary btn-sm" onClick={() => setAccount(r.account)}>
                            Open
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </div>
      </>
    );
  }

  const t = totals!;
  const compareLabel = COMPARE_LABEL[compare];
  const label = bucketLabel(g);
  const tip = bucketTooltip(g);

  // Campaign colours follow the campaign (ordered by spend over the period), not the filter.
  const camps = data.campaigns.results;
  const colors = colorMap(camps.map(campaignKey));
  const filtered = campaign ? camps.filter((r) => `${r.account}~${r.campaign_id}` === campaign) : camps;
  const advHref = (r: MetricRow) => workspaceHref(workspaceId, "campaigns", `&campaign=${encodeURIComponent(`${r.account}~${r.campaign_id}`)}`);
  const spendSlices: Slice[] = (() => {
    const head = camps.slice(0, 5).map((r) => ({
      key: campaignKey(r),
      label: String(r.campaign ?? r.campaign_id),
      value: toNum(r.cost) ?? 0,
      display: METRICS.cost.fmt(r.cost, r.currency),
      color: colors.get(campaignKey(r))!,
    }));
    const rest = camps.slice(5);
    if (rest.length) {
      const v = rest.reduce((a, r) => a + (toNum(r.cost) ?? 0), 0);
      head.push({ key: "other", label: `${rest.length} other campaigns`, value: v, display: METRICS.cost.fmt(v, currency), color: OTHER });
    }
    return head;
  })();
  const totalSpend = camps.reduce((a, r) => a + (toNum(r.cost) ?? 0), 0);

  // Per-campaign spend sparklines from one split trend.
  const splitRows = data.split.results as Record<string, unknown>[];
  const sparkFor = (r: MetricRow) => seriesOf(splitRows, range.start, range.end, g, "cost", (x) => x.account === r.account && String(x.campaign_id) === String(r.campaign_id)).values;

  // Breakdowns follow the selected metric; shares only for additive metrics.
  const brKey: MetricKey = def.additive ? metric : "conversions";
  const brDef = METRICS[brKey];
  const weekdays = groupSums(data.weekdays.results as Record<string, unknown>[], (r) => String(r.segment));
  const hours = groupSums(data.hours.results as Record<string, unknown>[], (r) => String(r.segment));
  const devices = [...groupSums(data.devices.results as Record<string, unknown>[], (r) => String(r.segment)).entries()]
    .map(([seg, sums]) => ({ seg, sums }))
    .sort((a, b) => (metricOf(b.sums, "cost") ?? 0) - (metricOf(a.sums, "cost") ?? 0));
  const deviceColors = colorMap(["MOBILE", "DESKTOP", "TABLET", "CONNECTED_TV", "OTHER"]);
  // Facebook / Instagram / ... (Meta accounts only): the device card can show this split instead.
  const placementRows = (data.placements?.results ?? []) as Record<string, unknown>[];
  const placementNames = new Map(placementRows.map((r) => [String(r.segment), String(r.placement ?? r.segment)]));
  const placements = [...groupSums(placementRows, (r) => String(r.segment)).entries()]
    .map(([seg, sums]) => ({ seg, sums }))
    .sort((a, b) => (metricOf(b.sums, "cost") ?? 0) - (metricOf(a.sums, "cost") ?? 0));
  const placementColors = colorMap(["facebook", "instagram", "messenger", "audience_network", "threads", "whatsapp"]);
  const hasPlacements = placements.length > 0;
  const byPlacement = hasPlacements && splitView === "placement";
  const slices = byPlacement ? placements : devices;
  const sliceLabel = (seg: string) => (byPlacement ? (placementNames.get(seg) ?? seg) : titleCase(seg));
  const sliceColor = (seg: string) => (byPlacement ? placementColors.get(seg) : deviceColors.get(seg)) ?? OTHER;
  const devTotal = slices.reduce((a, d) => a + (metricOf(d.sums, brKey) ?? 0), 0);
  const timeLabels = timeView === "day" ? DAYS : Array.from({ length: 24 }, (_, h) => String(h));
  const timeValues = timeLabels.map((d) => {
    const m = timeView === "day" ? weekdays.get(d) : hours.get(d);
    return m ? metricOf(m, brKey) : null;
  });

  const trendColor = METRIC_COLOR[metric];
  const cur = t[metric];
  const filterName = campaign ? String(filtered[0]?.campaign ?? "this campaign") : null;

  return (
    <>
      {head}
      <div className={`stack ${loading ? "stale" : ""}`}>
        {notes}
        {campaign && (
          <Note tone="neutral" icon={<IconInfo />} title={`Showing ${filterName} only`} action={<button className="btn btn-secondary btn-sm" onClick={() => setCampaign("")}>Show all campaigns</button>}>
            Every card and chart on this page is filtered to one campaign.
          </Note>
        )}

        {!campaign && <IntelligenceSummary workspaceId={workspaceId} page="overview" range={range} account={account} platform={platform} insights={insights} />}

        {!campaign && <FixThisWeek workspaceId={workspaceId} account={account} platform={platform} />}

        {!campaign && !account && <StoreStrip workspaceId={workspaceId} range={range} platform={platform} />}

        <div className="stat-grid">
          {(["cost", "conversions_value", "conversions", "roas"] as MetricKey[]).map((k, i) => (
            <StatCard
              key={k}
              hero={i === 0}
              icon={CARD_ICON[k]}
              label={k === "cost" ? "Ad spend" : k === "conversions_value" ? "Conversion value" : METRICS[k].label}
              value={METRICS[k].fmt(t[k]?.current, currency)}
              exact={METRICS[k].fmt(t[k]?.current, currency)}
              change={t[k]}
              def={METRICS[k]}
              currency={currency}
              color={METRIC_COLOR[k]}
              spark={sparks[k]}
              compareLabel={compareLabel}
              tip={METRICS[k].tip}
              onClick={() => setMetric(k)}
              active={metric === k}
            />
          ))}
        </div>

        <div className="grid-12">
          <div className="span-8">
            <ChartCard
              title="Performance trend"
              subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} by ${g}`}
              extra={<Segmented label="Metric" value={metric} options={TREND_METRICS.map((k) => ({ value: k, label: METRICS[k].label }))} onChange={setMetric} />}
              csv={() => ({
                headers: ["Period", `${def.label} (${fmtDay(range.start)} – ${fmtDay(range.end)})`, "Comparison period", `${def.label} (comparison)`],
                rows: series.labels.map((l, i) => [l, series.values[i], prevSeries.labels[i] ?? null, prevSeries.values[i] ?? null]),
              })}
              filename={`trend-${metric}`}
            >
              {(big) => (
                <>
                  <div className="chart-head-value">
                    <strong>{def.fmt(cur?.current, currency)}</strong>
                    <DeltaPill change={cur ?? null} def={def} currency={currency} />
                    <span className="small muted">{compareLabel}</span>
                    <span className="grow" />
                    <Legend
                      items={[
                        { key: "cur", label: `${fmtDay(range.start)} – ${fmtDay(range.end)}`, color: trendColor },
                        { key: "prev", label: compare === "year" ? "Previous year" : "Previous period", color: "var(--muted)", dashed: true },
                      ]}
                      hidden={hiddenTrend}
                      onToggle={toggleTrend}
                    />
                  </div>
                  <LineChart
                    labels={series.labels}
                    series={[
                      { key: "cur", label: def.label, color: trendColor, values: series.values },
                      { key: "prev", label: compare === "year" ? "Previous year" : "Previous period", color: "var(--muted)", values: prevSeries.values, labels: prevSeries.labels, dashed: true },
                    ]}
                    hidden={hiddenTrend}
                    format={(v) => def.fmt(v, currency)}
                    axisFormat={(v) => def.axis(v, currency)}
                    labelFormat={label}
                    tooltipLabel={tip}
                    height={big ? 460 : 250}
                    onPick={() => router.push(workspaceHref(workspaceId, "campaigns", campaign ? `&campaign=${encodeURIComponent(campaign)}` : ""))}
                  />
                </>
              )}
            </ChartCard>
          </div>
          <div className="span-4">
            <ChartCard
              title="Spend by campaign"
              subtitle="Click a campaign to open it"
              csv={() => ({ headers: ["Campaign", "Spend", "Share"], rows: camps.map((r) => [String(r.campaign ?? r.campaign_id), toNum(r.cost), totalSpend ? `${(((toNum(r.cost) ?? 0) / totalSpend) * 100).toFixed(1)}%` : null]) })}
            >
              {(big) =>
                camps.length ? (
                  <Donut
                    items={spendSlices}
                    center={METRICS.cost.short(totalSpend, currency)}
                    centerLabel="Total spend"
                    size={big ? 300 : 160}
                    onPick={(k) => {
                      const r = camps.find((c) => campaignKey(c) === k);
                      if (r) router.push(advHref(r));
                    }}
                    pickLabel="Open in Advertising"
                  />
                ) : (
                  <p className="small muted">No campaign spend in this period.</p>
                )
              }
            </ChartCard>
          </div>

          <div className="span-4">
            <TopInsights workspaceId={workspaceId} insights={insights && (insights.platform ?? "") === platform && insights.period.start === range.start && insights.period.end === range.end ? insights : null} />
          </div>
          <div className="span-4">
            <ChartCard
              title={`${brDef.label} by ${timeView === "day" ? "day of week" : "hour"}`}
              subtitle={timeView === "hour" ? "Account time zone" : undefined}
              extra={<Segmented label="Time" value={timeView} options={[{ value: "day", label: "Day" }, { value: "hour", label: "Hour" }]} onChange={setTimeView} />}
              csv={() => ({ headers: [timeView === "day" ? "Day" : "Hour", brDef.label], rows: timeLabels.map((l, i) => [l, timeValues[i]]) })}
            >
              {(big) => (
                <ColumnChart
                  labels={timeLabels}
                  values={timeValues}
                  color={METRIC_COLOR[brKey]}
                  format={(v) => brDef.fmt(v, currency)}
                  labelFormat={timeView === "day" ? (d) => d.slice(0, 3) : (h) => (Number(h) % 6 === 0 ? h.padStart(2, "0") : "")}
                  tooltipLabel={timeView === "day" ? (d) => d : (h) => `${h.padStart(2, "0")}:00 – ${h.padStart(2, "0")}:59`}
                  share={timeView === "day"}
                  height={big ? 420 : 190}
                />
              )}
            </ChartCard>
          </div>
          <div className="span-4">
            <ChartCard
              title={`${brDef.label} by ${byPlacement ? "Meta placement" : "device"}`}
              subtitle={byPlacement ? "Meta Ads accounts only" : undefined}
              extra={
                hasPlacements ? (
                  <Segmented
                    label="Split"
                    value={splitView}
                    options={[
                      { value: "device", label: "Device" },
                      { value: "placement", label: "FB / IG" },
                    ]}
                    onChange={setSplitView}
                  />
                ) : undefined
              }
              csv={() => ({
                headers: [byPlacement ? "Placement" : "Device", brDef.label, "Spend", "ROAS"],
                rows: slices.map((d) => [sliceLabel(d.seg), metricOf(d.sums, brKey), metricOf(d.sums, "cost"), metricOf(d.sums, "roas")]),
              })}
            >
              {(big) =>
                slices.length ? (
                  <Donut
                    items={slices.map((d) => ({
                      key: d.seg,
                      label: sliceLabel(d.seg),
                      value: metricOf(d.sums, brKey) ?? 0,
                      display: brDef.fmt(metricOf(d.sums, brKey), currency),
                      color: sliceColor(d.seg),
                    }))}
                    center={brDef.short(devTotal, currency)}
                    centerLabel={brDef.label}
                    size={big ? 280 : 150}
                  />
                ) : (
                  <p className="small muted">No device data for this period yet.</p>
                )
              }
            </ChartCard>
          </div>

          <div className="span-8">
            <section className="card">
              <div className="card-head">
                <h2>Campaign performance</h2>
                <div className="row">
                  <select className="select" aria-label="Filter the overview by campaign" value={campaign} onChange={(e) => setCampaign(e.target.value)}>
                    <option value="">All campaigns</option>
                    {camps.map((r) => (
                      <option key={campaignKey(r)} value={`${r.account}~${r.campaign_id}`}>
                        {String(r.campaign ?? r.campaign_id)}
                      </option>
                    ))}
                  </select>
                  <Link className="small" href={workspaceHref(workspaceId, "campaigns")}>
                    View details <IconArrowRight size={14} style={{ verticalAlign: -2 }} />
                  </Link>
                </div>
              </div>
              <div className="card-body" style={{ paddingLeft: 8, paddingRight: 8 }}>
                <div className="table-wrap">
                  <table className="data">
                    <thead>
                      <tr>
                        <th>Campaign</th>
                        <th>Status</th>
                        <th className="num">Spend</th>
                        <th className="num hide-sm">Clicks</th>
                        <th className="num hide-sm">CTR</th>
                        <th className="num">Conv.</th>
                        <th className="num hide-sm">Cost / conv.</th>
                        <th className="num">Conv. value</th>
                        <th className="num">ROAS</th>
                        <th className="hide-sm" aria-label="Spend trend" />
                      </tr>
                    </thead>
                    <tbody>
                      {filtered.slice(0, 10).map((r) => (
                        <tr key={campaignKey(r)} style={{ cursor: "pointer" }} onClick={() => router.push(advHref(r))} title="Open in Advertising">
                          <td className="name">
                            <span className="row" style={{ gap: 10 }}>
                              <span className="dot-key" style={{ background: colors.get(campaignKey(r)) }} />
                              <span className="grow">
                                <span className="truncate" style={{ display: "block", maxWidth: 260 }}>
                                  {String(r.campaign ?? r.campaign_id)}
                                </span>
                                <span className="cell-sub">{r.channel ? titleCase(String(r.channel)) : "—"}</span>
                              </span>
                            </span>
                          </td>
                          <td>
                            <StatusChip status={r.status} />
                          </td>
                          <td className="num">{METRICS.cost.fmt(r.cost, r.currency)}</td>
                          <td className="num hide-sm">{METRICS.clicks.fmt(r.clicks, r.currency)}</td>
                          <td className="num hide-sm">{METRICS.ctr.fmt(r.ctr, r.currency)}</td>
                          <td className="num">{METRICS.conversions.short(r.conversions, r.currency)}</td>
                          <td className="num hide-sm">{METRICS.cost_per_conversion.fmt(r.cost_per_conversion, r.currency)}</td>
                          <td className="num">{METRICS.conversions_value.fmt(r.conversions_value, r.currency)}</td>
                          <td className="num">{METRICS.roas.fmt(r.roas, r.currency)}</td>
                          <td className="hide-sm">
                            <Spark values={sparkFor(r)} color={colors.get(campaignKey(r)) ?? OTHER} width={72} height={22} />
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {filtered.length > 10 && (
                  <div className="xsmall muted" style={{ padding: "10px 12px 0" }}>
                    Top 10 of {filtered.length} by spend. <Link href={workspaceHref(workspaceId, "campaigns")}>See all campaigns</Link>
                  </div>
                )}
              </div>
            </section>
          </div>
          <div className="span-4 stack" style={{ alignContent: "start" }}>
            <GoalProgressCard workspaceId={workspaceId} compact canEdit={canEditGoals} />
            {s.results.length > 1 && !campaign && (
              <section className="card">
                <div className="card-head">
                  <h2>Accounts</h2>
                  <span className="xsmall muted">Spend</span>
                </div>
                <div className="card-body">
                  {s.results.map((r) => (
                    <div key={r.account} className="spread small" style={{ padding: "6px 0" }}>
                      <button className="btn-link" onClick={() => setAccount(r.account)} title="Show only this account">
                        {r.account_name ?? r.account}
                      </button>
                      <span className="tabular">{METRICS.cost.fmt((r.cost as Change | undefined)?.current, r.currency)}</span>
                    </div>
                  ))}
                </div>
              </section>
            )}
          </div>
        </div>
        {!campaign && !account && <WebsiteStrip workspaceId={workspaceId} range={range} />}
        <p className="xsmall muted">
          <IconCursor size={12} style={{ verticalAlign: -2 }} /> {platform === "meta_ads" ? "Meta" : platform === "google_ads" ? "Google" : "Platform"}-reported figures for {fmtDay(range.start, true)} – {fmtDay(range.end, true)}, compared with{" "}
          {fmtDay(prevRange.start, true)} – {fmtDay(prevRange.end, true)} ({daysBetween(range.start, range.end)} days). Conversion value is what the ad platform assigns to conversions, not verified sales. Conversions are counted on the click date.
        </p>
      </div>
    </>
  );
}
