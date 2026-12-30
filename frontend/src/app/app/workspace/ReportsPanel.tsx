"use client";

/*
 * Reports (Dec 2026 redesign): headline figures for the period, conversion value against
 * spend over time, spend by campaign type and every downloadable file, by kind.
 *
 * Figures are the ad platforms' own (conversion value is never called revenue). There is
 * no saved-report history yet, so the table lists the report files themselves.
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
import { IconDownload, IconInfo, IconLock, IconReports } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { ProNote } from "@/components/ProGate";
import { usePlan } from "@/lib/plan";
import { Note } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { ChartCard, Donut, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";

type Totals = Record<string, Change>;
type Pack = "all" | "performance" | "advertising" | "products";

const PACKS: { id: Pack; title: string; reports: string[] }[] = [
  { id: "all", title: "All files", reports: [] },
  { id: "performance", title: "Performance", reports: ["campaign_daily", "campaign_monthly", "conversion_actions"] },
  {
    id: "advertising",
    title: "Advertising",
    reports: ["campaign_daily", "ad_group_daily", "ad_daily", "keyword_daily", "search_term_daily", "campaigns", "ad_groups", "ads", "keywords"],
  },
  { id: "products", title: "Products", reports: ["product_daily", "asset_group_daily", "asset_groups"] },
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
  const [pack, setPack] = useState<Pack>("all");
  const [hidden, toggle] = useToggleSet();
  const latest = useRef("");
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
    .filter((r) => pack === "all" || packDef.reports.includes(r.name))
    .sort((a, b) => orderOf(a.name) - orderOf(b.name));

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
            {(["cost", "conversions", "conversion_rate", "roas"] as MetricKey[]).map((k) => (
              <StatCard
                key={k}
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
                subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} by ${g} · platform-reported`}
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
                subtitle={accounts.some((a) => a.platform === "meta_ads") ? "Google Ads types and Meta Ads objectives" : undefined}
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

        <section className="card" style={{ overflow: "hidden" }}>
          <div className="card-head">
            <h2>Report files</h2>
            <span className="xsmall muted">
              CSV, {fmtRange(range.start, range.end)}
              {account ? ` · ${accountName}` : ""}
            </span>
          </div>
          <div className="view-tabs" role="group" aria-label="Kind of report" style={{ marginBottom: mayExport ? 0 : 14 }}>
            {PACKS.map((p) => (
              <button key={p.id} type="button" aria-pressed={pack === p.id} onClick={() => setPack(p.id)}>
                {p.title}
              </button>
            ))}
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
                          <span style={{ display: "block", fontWeight: 500 }}>{r.title}</span>
                          <span className="cell-sub">{GROUP_OF[r.name] ?? titleCase(r.kind)}</span>
                        </td>
                        <td className={`tabular small ${cov.ready ? "" : "muted"}`}>{cov.text}</td>
                        <td className="num">
                          <a
                            className="btn btn-secondary btn-sm"
                            href={href}
                            download
                            aria-disabled={!cov.ready || !canExport}
                            aria-label={`Download ${r.title} as CSV`}
                            title={`Download ${r.title} as CSV for ${r.kind === "entity" ? "current settings" : fmtRange(range.start, range.end)}`}
                          >
                            <IconDownload /> CSV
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
