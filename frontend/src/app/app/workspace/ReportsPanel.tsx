"use client";

/*
 * Reports (Dec 2026 redesign): headline figures for the period, conversion value against
 * spend over time, spend by campaign type, report packs and every downloadable file.
 *
 * Only Google Ads data exists, so the mockup's revenue, orders, profit and revenue by
 * channel are replaced by Google-reported figures (conversion value is never called
 * revenue). Customer reports need Shopify and are shown as planned, without an action.
 * There is no saved-report history yet, so the table lists the report files themselves.
 */

import Link from "next/link";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { AccountSync, api, Change, Envelope, MetricRow, ReportInfo, SummaryRow } from "@/lib/api";
import { fmtDay, fmtRange, titleCase, toNum } from "@/lib/format";
import { MetricKey, METRICS } from "@/lib/metrics";
import { colorMap, METRIC_COLOR } from "@/lib/palette";
import { bucketLabel, bucketTooltip, granularityFor, seriesOf } from "@/lib/periods";
import { defaultMonth, monthName } from "@/lib/report";
import { handleError } from "@/lib/session";
import { IconBars, IconBox, IconCampaigns, IconDownload, IconInfo, IconLock, IconReports, IconTarget, IconTrend, IconUsers, IconWallet, IconCursor } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { ProNote } from "@/components/ProGate";
import { usePlan } from "@/lib/plan";
import { Chip, Note } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { ChartCard, Donut, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";

type Totals = Record<string, Change>;
type Pack = "performance" | "advertising" | "products" | "customers" | "custom";

const PACKS: { id: Pack; title: string; text: string; icon: ReactNode; color: string; reports: string[]; planned?: string }[] = [
  {
    id: "performance",
    title: "Performance report",
    text: "Spend, clicks, conversions and conversion value over time",
    icon: <IconTrend size={22} />,
    color: "var(--c-growth)",
    reports: ["campaign_daily", "campaign_monthly", "conversion_actions"],
  },
  {
    id: "advertising",
    title: "Advertising report",
    text: "Campaign, ad group, ad, keyword and search term performance",
    icon: <IconCampaigns size={22} />,
    color: "var(--c-conv)",
    reports: ["campaign_daily", "ad_group_daily", "ad_daily", "keyword_daily", "search_term_daily", "campaigns", "ad_groups", "ads", "keywords"],
  },
  {
    id: "products",
    title: "Product report",
    text: "Shopping and Performance Max products and asset groups",
    icon: <IconBox size={22} />,
    color: "var(--c-traffic)",
    reports: ["product_daily", "asset_group_daily", "asset_groups"],
  },
  {
    id: "customers",
    title: "Customer report",
    text: "New vs. returning customers and lifetime value",
    icon: <IconUsers size={22} />,
    color: "var(--c-attention)",
    reports: [],
    planned: "Needs Shopify (planned)",
  },
  {
    id: "custom",
    title: "All report files",
    text: "Pick any report, breakdown or settings file",
    icon: <IconBars size={22} />,
    color: "var(--c-decline)",
    reports: [],
  },
];

const GROUP_OF: Record<string, string> = {
  campaign_daily: "Performance by day",
  ad_group_daily: "Performance by day",
  ad_daily: "Performance by day",
  keyword_daily: "Performance by day",
  search_term_daily: "Performance by day",
  device_daily: "Breakdown by day",
  country_daily: "Breakdown by day",
  hour_daily: "Breakdown by day",
  asset_group_daily: "Breakdown by day",
  product_daily: "Breakdown by day",
  campaign_monthly: "Older history, monthly totals",
  campaigns: "Current settings",
  ad_groups: "Current settings",
  ads: "Current settings",
  keywords: "Current settings",
  conversion_actions: "Current settings",
  asset_groups: "Current settings",
};
const ORDER = Object.keys(GROUP_OF);
const orderOf = (n: string) => (ORDER.includes(n) ? ORDER.indexOf(n) : ORDER.length);

const CARD_ICON: Partial<Record<MetricKey, ReactNode>> = {
  cost: <IconWallet />,
  conversions: <IconTarget />,
  conversion_rate: <IconCursor />,
  roas: <IconBars />,
};

function coverage(report: ReportInfo, accounts: AccountSync[]): { text: string; ready: boolean } {
  if (report.kind === "entity") return { text: "Latest settings", ready: accounts.length > 0 };
  const covs = accounts.flatMap((a) => a.reports.filter((r) => r.report === report.name)).filter((r) => r.first_date);
  if (covs.length === 0) return { text: "Not imported yet", ready: false };
  const from = covs.map((c) => c.first_date!).sort()[0];
  const to = covs.map((c) => c.last_date!).sort().reverse()[0];
  return { text: `${fmtDay(from, true)} – ${fmtDay(to, true)}`, ready: true };
}

interface Data {
  key: string;
  summary: Envelope<SummaryRow, Totals>;
  trend: Envelope<MetricRow>;
  campaigns: Envelope<MetricRow>;
}

export function ReportsPanel({
  workspaceId,
  range,
  account,
  accounts,
  head,
  canExport: mayExport = true,
}: {
  workspaceId: string;
  range: Range;
  account: string;
  accounts: AccountSync[];
  head: ReactNode;
  canExport?: boolean;
}) {
  const { full } = usePlan().plan;
  const canExport = mayExport && full;
  const [reports, setReports] = useState<ReportInfo[] | null>(null);
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [pack, setPack] = useState<Pack>("custom");
  const [hidden, toggle] = useToggleSet();
  const latest = useRef("");
  const files = useRef<HTMLElement>(null);
  const g = granularityFor(range);
  const key = `${range.start}|${range.end}|${account}`;

  useEffect(() => {
    setError(null);
    api
      .reports(workspaceId)
      .then(setReports)
      .catch((err) => setError(handleError(err, "Could not load reports.")));
  }, [workspaceId, retry]);

  useEffect(() => {
    latest.current = key;
    const p = { start: range.start, end: range.end, account: account || undefined };
    const get = <E,>(path: string, params: Record<string, string | undefined>) => api.metrics<E>(workspaceId, path, params as never);
    Promise.all([
      get<Envelope<SummaryRow, Totals>>("summary", { ...p, compare: "previous" }),
      get<Envelope<MetricRow>>("trend", { ...p, granularity: g }),
      get<Envelope<MetricRow>>("rank/campaigns", { ...p, limit: "200" }),
    ])
      .then(([summary, trend, campaigns]) => latest.current === key && setData({ key, summary, trend, campaigns }))
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load report figures.")));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workspaceId, key, g, retry]);

  const byName = useMemo(() => Object.fromEntries((reports ?? []).map((r) => [r.name, r])), [reports]);
  const accountName = accounts.find((a) => a.customer_id === account)?.name ?? account;
  const currency = data?.summary.currency ?? null;
  const totals = data?.summary.totals ?? null;
  const trendRows = (data?.trend.results ?? []) as Record<string, unknown>[];
  const value = useMemo(() => seriesOf(trendRows, range.start, range.end, g, "conversions_value"), [trendRows, range, g]);
  const spend = useMemo(() => seriesOf(trendRows, range.start, range.end, g, "cost"), [trendRows, range, g]);
  const sparks = useMemo(() => {
    const out: Partial<Record<MetricKey, (number | null)[]>> = {};
    for (const k of ["cost", "conversions", "conversion_rate", "roas"] as MetricKey[]) out[k] = seriesOf(trendRows, range.start, range.end, g, k).values;
    return out;
  }, [trendRows, range, g]);

  // Spend by campaign type (Google's advertising channel): the only "channel" split we have.
  const types = useMemo(() => {
    const m = new Map<string, number>();
    for (const r of data?.campaigns.results ?? []) {
      const ch = r.channel ? titleCase(String(r.channel).replace(/_/g, " ")) : "Other";
      m.set(ch, (m.get(ch) ?? 0) + (toNum(r.cost) ?? 0));
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [data]);
  const typeColors = colorMap(types.map(([k]) => k));
  const typeTotal = types.reduce((a, [, v]) => a + v, 0);

  const packDef = PACKS.find((p) => p.id === pack)!;
  const listed = (reports ?? [])
    .filter((r) => pack === "custom" || packDef.reports.includes(r.name))
    .sort((a, b) => orderOf(a.name) - orderOf(b.name));
  const packReady = (p: (typeof PACKS)[number]) => p.reports.some((n) => byName[n] && coverage(byName[n], accounts).ready);

  if (error && !reports && !data) {
    return (
      <>
        {head}
        <ErrorState title="Could not load reports" message={error} onRetry={() => setRetry((n) => n + 1)} />
      </>
    );
  }

  const label = bucketLabel(g);
  return (
    <>
      {head}
      <div className="stack">
        {!full && <ProNote title="Report downloads are part of Pro">On Free you can see the figures here. Pro adds CSV files and the monthly client report as PDF.</ProNote>}
        {canExport && (
          <section className="card card-pad spread" style={{ flexWrap: "wrap" }}>
            <span className="row" style={{ gap: 14 }}>
              <span className="icon-sq">
                <IconReports />
              </span>
              <span>
                <h2>Monthly client report</h2>
                <span className="small muted">One clean page set with your logo, ready to save as PDF and send.</span>
              </span>
            </span>
            <Link className="btn btn-primary" href={`/app/report/?id=${workspaceId}`}>
              Open {monthName(defaultMonth(), false)} report
            </Link>
          </section>
        )}
        {error && (
          <Note tone="bad" icon={<IconInfo />} title="Couldn't refresh everything">
            {error}
          </Note>
        )}
        {!data ? (
          <LoadingState variant="kpis" label="Loading report figures" />
        ) : totals ? (
          <div className="stat-grid">
            {(["cost", "conversions", "conversion_rate", "roas"] as MetricKey[]).map((k, i) => (
              <StatCard
                key={k}
                hero={i === 0}
                icon={CARD_ICON[k]}
                label={k === "cost" ? "Ad spend" : k === "conversion_rate" ? "Conversion rate" : METRICS[k].label}
                value={METRICS[k].fmt(totals[k]?.current, currency)}
                change={totals[k]}
                def={METRICS[k]}
                currency={currency}
                color={METRIC_COLOR[k]}
                spark={sparks[k]}
                compareLabel="vs. previous period"
                tip={METRICS[k].tip}
              />
            ))}
          </div>
        ) : (
          <Note tone="neutral" icon={<IconInfo />} title={data.summary.results.length > 1 ? "These accounts use different currencies" : "No ad activity in this period"}>
            {data.summary.results.length > 1 ? "Pick one account to see its figures. Report files below still work for every account." : "Pick another period, or download report files below."}
          </Note>
        )}

        {data && totals && (
          <div className="grid-12">
            <div className="span-8">
              <ChartCard
                title="Conversion value vs. ad spend"
                subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} by ${g} · Google-reported`}
                csv={() => ({ headers: ["Period", "Conversion value", "Spend"], rows: value.labels.map((l, i) => [l, value.values[i], spend.values[i]]) })}
                filename="conversion-value-vs-spend"
              >
                {(big) => (
                  <>
                    <div className="chart-head-value">
                      <Legend
                        items={[
                          { key: "value", label: "Conversion value", color: METRIC_COLOR.conversions_value },
                          { key: "spend", label: "Ad spend", color: METRIC_COLOR.cost },
                        ]}
                        hidden={hidden}
                        onToggle={toggle}
                      />
                    </div>
                    <LineChart
                      labels={value.labels}
                      series={[
                        { key: "value", label: "Conversion value", color: METRIC_COLOR.conversions_value, values: value.values },
                        { key: "spend", label: "Ad spend", color: METRIC_COLOR.cost, values: spend.values },
                      ]}
                      hidden={hidden}
                      format={(v) => METRICS.cost.fmt(v, currency)}
                      axisFormat={(v) => METRICS.cost.axis(v, currency)}
                      labelFormat={label}
                      tooltipLabel={bucketTooltip(g)}
                      height={big ? 460 : 250}
                    />
                  </>
                )}
              </ChartCard>
            </div>
            <div className="span-4">
              <ChartCard
                title="Spend by campaign type"
                subtitle="Google Ads only; other channels need their integration"
                csv={() => ({ headers: ["Campaign type", "Spend", "Share"], rows: types.map(([k, v]) => [k, v, typeTotal ? `${((v / typeTotal) * 100).toFixed(1)}%` : null]) })}
              >
                {(big) =>
                  types.length ? (
                    <Donut
                      items={types.map(([k, v]) => ({ key: k, label: k, value: v, display: METRICS.cost.fmt(v, currency), color: typeColors.get(k)! }))}
                      center={METRICS.cost.short(typeTotal, currency)}
                      centerLabel="Total spend"
                      size={big ? 300 : 160}
                    />
                  ) : (
                    <p className="small muted">No campaign spend in this period.</p>
                  )
                }
              </ChartCard>
            </div>
          </div>
        )}

        <section className="card">
          <div className="card-head">
            <h2>Create a report</h2>
            <span className="xsmall muted">CSV files for {fmtRange(range.start, range.end)}{account ? ` · ${accountName}` : ""}</span>
          </div>
          <div className="card-body">
            <div className="pack-grid">
              {PACKS.map((p) => {
                const disabled = !!p.planned || (p.id !== "custom" && reports !== null && !packReady(p));
                return (
                  <button
                    key={p.id}
                    type="button"
                    className={`pack ${pack === p.id ? "on" : ""}`}
                    style={{ ["--tint" as string]: p.color }}
                    disabled={disabled}
                    aria-pressed={pack === p.id}
                    onClick={() => {
                      setPack(p.id);
                      files.current?.scrollIntoView({ behavior: "smooth", block: "start" });
                    }}
                  >
                    <span className="pack-icon">{p.icon}</span>
                    <strong>{p.title}</strong>
                    <span className="small muted">{p.text}</span>
                    {p.planned ? <Chip>{p.planned}</Chip> : disabled ? <Chip>No data imported</Chip> : null}
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        <section className="card" ref={files} style={{ overflow: "hidden", scrollMarginTop: 90 }}>
          <div className="card-head">
            <h2>{pack === "custom" ? "Report files" : packDef.title}</h2>
            {pack !== "custom" && (
              <button className="btn-link small" onClick={() => setPack("custom")}>
                Show all files
              </button>
            )}
          </div>
          {!mayExport && (
            <div style={{ padding: "0 22px 14px" }}>
              <Note icon={<IconLock />}>Your role can view reports but not download them. Ask an owner, admin or manager.</Note>
            </div>
          )}
          {!reports ? (
            <div className="card-pad">
              <LoadingState variant="list" rows={4} label="Loading reports" />
            </div>
          ) : (
            <div className="table-wrap">
              <table className="data report-table">
                <thead>
                  <tr>
                    <th>Report name</th>
                    <th>Data available</th>
                    <th>Format</th>
                    <th>Status</th>
                    <th className="num">Download</th>
                  </tr>
                </thead>
                <tbody>
                  {listed.map((r) => {
                    const cov = coverage(r, accounts);
                    const href = api.exportUrl(workspaceId, r.name, r.kind === "entity" ? { account } : { start: range.start, end: range.end, account });
                    return (
                      <tr key={r.name}>
                        <td>
                          <span className="row" style={{ gap: 12 }}>
                            <span className="icon-sq">
                              <IconReports />
                            </span>
                            <span>
                              <span style={{ display: "block", fontWeight: 500 }}>{r.title}</span>
                              <span className="cell-sub">{GROUP_OF[r.name] ?? titleCase(r.kind)}</span>
                            </span>
                          </span>
                        </td>
                        <td className="tabular small">{cov.text}</td>
                        <td>
                          <span className="file-chip">CSV</span>
                        </td>
                        <td>
                          <Chip tone={cov.ready ? "good" : "neutral"}>{cov.ready ? "Ready" : "Not imported"}</Chip>
                        </td>
                        <td className="num">
                          <a
                            className="btn btn-ghost btn-sm icon-btn"
                            href={href}
                            download
                            aria-disabled={!cov.ready || !canExport}
                            aria-label={`Download ${r.title} as CSV`}
                            title={`Download ${r.title} as CSV for ${r.kind === "entity" ? "current settings" : fmtRange(range.start, range.end)}`}
                          >
                            <IconDownload />
                          </a>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
          <div className="card-foot" style={{ justifyContent: "flex-start" }}>
            <span className="xsmall muted">
              Opens in Excel or Google Sheets. Money is in each account&apos;s currency; dates are the account&apos;s own reporting days. Daily files follow the date range above.
            </span>
          </div>
        </section>
      </div>
    </>
  );
}
