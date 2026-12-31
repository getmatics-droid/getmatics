"use client";

/*
 * Overview: "Am I really making money, and what needs me?"
 *
 * One screen first: what was kept, a question box, "Fix this week", five figures and three
 * charts. Below: the intelligence summary, how the ads are doing, goals and the website.
 * Detail by day, device, account and campaign is on Advertising.
 *
 * Without a Shopify store (or filtered to an account or campaign) it is about the ads:
 * conversion value is platform-reported and is never called sales or turned into profit.
 * A day without imported data is a gap, never a zero.
 */

import Link from "next/link";
import { useRouter } from "next/navigation";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { AdPlatform, api, Change, Envelope, MetricRow, PLATFORM_LABEL, SummaryRow } from "@/lib/api";
import { addDays, daysBetween, fmtDay, iso, parseDay, titleCase, toNum } from "@/lib/format";
import { MetricKey, METRICS } from "@/lib/metrics";
import { METRIC_COLOR } from "@/lib/palette";
import { bucketLabel, bucketTooltip, Compare, COMPARE_LABEL, comparisonRange, granularityFor, seriesOf } from "@/lib/periods";
import { handleError } from "@/lib/session";
import { ChartCard, DeltaPill, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";
import { IconAlert, IconArrowRight, IconCalendar, IconCursor, IconInfo } from "@/components/icons";
import { Range, rangeLabel } from "@/components/RangePicker";
import { SeePro } from "@/components/ProGate";
import { usePlan } from "@/lib/plan";
import { Note, Segmented } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { workspaceHref } from "@/components/AppShell";
import { CampaignBars, OverviewHero, StoreCharts, StoreFigures, storeHeadline } from "./OverviewTop";
import { FixThisWeek } from "./FixThisWeek";
import { GoalProgressCard } from "./Goals";
import { useInsights } from "./Insights";
import { ProfitPanel } from "./Profit";
import { useSales } from "./Sales";
import { AskPanel, IntelligenceSummary } from "./Summary";
import { WebsiteStrip } from "./Website";

type Totals = Record<string, Change>;
type TrendEnv = Envelope<MetricRow> & { granularity?: string };

interface Payload {
  key: string;
  summary: Envelope<SummaryRow, Totals>;
  trend: TrendEnv;
  prevTrend: TrendEnv | null;
  campaigns: Envelope<MetricRow>;
}

export { granularityFor };

const TREND_METRICS: MetricKey[] = ["conversions_value", "cost", "conversions", "roas", "clicks", "cost_per_conversion"];
export const campaignKey = (r: { account?: unknown; campaign_id?: unknown }) => `${r.account}-${r.campaign_id}`;

function StatusChip({ status }: { status: unknown }) {
  if (!status) return <span className="muted">—</span>;
  const s = String(status).toLowerCase();
  return <span className={`status-chip ${s}`}>{titleCase(s)}</span>;
}
export { StatusChip };

export function Dashboard({
  workspaceId,
  range,
  setRange,
  account,
  setAccount,
  compare,
  campaign,
  setCampaign,
  bar,
  workspaceName,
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
  /** How fresh the figures are, the filters and the credits. */
  bar: ReactNode;
  workspaceName: string;
  importing: boolean;
}) {
  const router = useRouter();
  const { full } = usePlan().plan;
  const [data, setData] = useState<Payload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<MetricKey>("conversions_value");
  const [hiddenTrend, toggleTrend] = useToggleSet();
  const { data: insights } = useInsights(workspaceId, range, account, 0, false, platform);
  const [costsVersion, setCostsVersion] = useState(0);
  // The whole store: not shown when the page is filtered to one ad account or campaign.
  const { data: store, error: storeError } = useSales(workspaceId, range, 1, compare, costsVersion);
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
      // Days before the last 30 are part of Pro.
      full ? get<TrendEnv>("trend", { ...prev, granularity: g }) : Promise.resolve(null),
      get<Envelope<MetricRow>>("rank/campaigns", { ...all, limit: "50" }),
    ])
      .then(([summary, trend, prevTrend, campaigns]) => {
        if (latest.current !== key) return; // a newer request owns the screen
        setData({ key, summary, trend, prevTrend, campaigns });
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
    () => seriesOf((data?.prevTrend?.results ?? []) as Record<string, unknown>[], prevRange.start, prevRange.end, g, metric),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [data, prevRange.start, prevRange.end, g, metric],
  );

  // The store's figures are the whole store's: not with one ad account or campaign picked.
  const stores = !campaign && !account && store !== null && store.stores.length > 0 ? store : null;
  const cur = stores?.currencies.length === 1 ? stores.currencies[0] : null;
  const period = rangeLabel(range);
  const against = compare === "year" ? "vs. last year" : `vs. ${daysBetween(range.start, range.end)} days before`;
  const why = data ? insights?.questions?.find((q) => q.id === "sales_change_reason" && q.answer) : undefined;

  const head = (
    <header className="page-head">
      <p className="ov-crumb">
        {campaign ? (data?.campaigns.results.find((r) => `${r.account}~${r.campaign_id}` === campaign)?.campaign as string) || "One campaign" : workspaceName}, {rangeLabel(range).replace(/^L/, "l")}
      </p>
      {bar}
    </header>
  );
  const hero = (headline: ReactNode) => (
    <OverviewHero
      headline={headline}
      ask={!campaign && <AskPanel key={workspaceId} workspaceId={workspaceId} page="overview" range={range} account={account} suggest={why ? why.question : undefined} autoFocus={false} hero />}
      fixes={
        !campaign &&
        (full ? (
          <FixThisWeek workspaceId={workspaceId} account={account} platform={platform} />
        ) : (
          <section className="fixes">
            <div className="fixes-head">
              <h2>Fix this week</h2>
            </div>
            <p className="small ink-2">A short list of what to fix first, ranked by the money at stake. It is part of Pro.</p>
            <SeePro />
          </section>
        ))
      }
    />
  );
  const setCosts = () => setCostsVersion((v) => v + 1);
  // Headline, figures and charts of the store; the ads' campaigns go between the charts when there are any.
  const storeTop = (campaigns: ReactNode) =>
    stores && (
      <>
        {hero(cur ? storeHeadline(cur) : `Your stores sell in ${stores.currencies.length} currencies`)}
        {cur && <StoreFigures cur={cur} platform={platform} period={period} against={against} />}
        {(!cur || cur.profit.status !== "ok") && <ProfitPanel workspaceId={workspaceId} data={stores} error={null} canEdit={canEditGoals} onCostsSaved={setCosts} />}
        {cur && <StoreCharts workspaceId={workspaceId} data={stores} cur={cur} range={range} g={g} canEdit={canEditGoals} campaigns={campaigns} />}
      </>
    );
  const storeNote = storeError && !campaign && !account && (
    <Note tone="bad" icon={<IconAlert />} title="Couldn't load your sales and profit">
      {storeError}
    </Note>
  );

  // ---------- states ----------
  if (!data && error) {
    return (
      <>
        {head}
        <div className="stack">
          {stores ? storeTop(null) : <h1>Overview</h1>}
          {storeNote}
          <ErrorState title={stores ? "Could not load your ads" : "Could not load the overview"} message={error} onRetry={() => setRetry((n) => n + 1)} />
        </div>
      </>
    );
  }
  if (!data || (!store && !storeError)) {
    return (
      <>
        {head}
        <h1 className="sr-only">Overview</h1>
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
          {storeNote}
          {storeTop(null) || hero("No ad activity in this period")}
          <section className="card">
            <div className="empty">
              <span className="icon-sq lg">
                <IconCalendar size={20} />
              </span>
              <h2>{stores ? "No ad activity in this period" : "Nothing to show for these days"}</h2>
              <p>
                {s.last_activity
                  ? `The latest day with spend or impressions is ${fmtDay(s.last_activity, true)}. Campaigns may be paused.`
                  : importing
                    ? "The first days are still importing. This fills in within a few minutes."
                    : "No campaign activity has been imported for these accounts."}
              </p>
              {s.last_activity && full && (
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
          {storeNote}
          {storeTop(null) || hero("Your ads in each currency")}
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
  const camps = data.campaigns.results;
  const advHref = (r: MetricRow) => workspaceHref(workspaceId, "campaigns", `&campaign=${encodeURIComponent(`${r.account}~${r.campaign_id}`)}`);
  const TOP = 6;
  const restSpend = camps.slice(TOP).reduce((a, r) => a + (toNum(r.cost) ?? 0), 0);
  const trendColor = METRIC_COLOR[metric];
  const now = t[metric];

  const campaignCard = !campaign && camps.length > 0 && (
    <div className="ov-tint">
      <ChartCard title="Ad spend by campaign" subtitle={platform ? `${PLATFORM_LABEL[platform as AdPlatform]}, ${period.replace(/^L/, "l")}` : period} csv={() => ({ headers: ["Campaign", "Spend"], rows: camps.map((r) => [String(r.campaign ?? r.campaign_id), toNum(r.cost)]) })}>
        {() => (
          <CampaignBars
            items={camps.slice(0, TOP).map((r) => ({ key: campaignKey(r), label: String(r.campaign ?? r.campaign_id), value: toNum(r.cost) ?? 0, display: METRICS.cost.fmt(r.cost, r.currency) }))}
            rest={camps.length > TOP ? `${camps.length - TOP} more: ${METRICS.cost.fmt(restSpend, currency)}` : undefined}
            onPick={(k) => {
              const r = camps.find((c) => campaignKey(c) === k);
              if (r) router.push(advHref(r));
            }}
          />
        )}
      </ChartCard>
    </div>
  );
  const trendCard = (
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
            <strong>{def.fmt(now?.current, currency)}</strong>
            <DeltaPill change={now ?? null} def={def} currency={currency} />
            <span className="small muted">{compareLabel}</span>
            <span className="grow" />
            <Legend
              items={[
                { key: "cur", label: `${fmtDay(range.start)} – ${fmtDay(range.end)}`, color: trendColor },
                ...(full ? [{ key: "prev", label: compare === "year" ? "Previous year" : "Previous period", color: "var(--muted)", dashed: true }] : []),
              ]}
              hidden={hiddenTrend}
              onToggle={toggleTrend}
            />
          </div>
          <LineChart
            labels={series.labels}
            series={[
              { key: "cur", label: def.label, color: trendColor, values: series.values },
              ...(full ? [{ key: "prev", label: compare === "year" ? "Previous year" : "Previous period", color: "var(--muted)", values: prevSeries.values, labels: prevSeries.labels, dashed: true }] : []),
            ]}
            hidden={hiddenTrend}
            format={(v) => def.fmt(v, currency)}
            axisFormat={(v) => def.axis(v, currency)}
            labelFormat={bucketLabel(g)}
            tooltipLabel={bucketTooltip(g)}
            height={big ? 460 : 250}
            onPick={() => router.push(workspaceHref(workspaceId, "campaigns", campaign ? `&campaign=${encodeURIComponent(campaign)}` : ""))}
          />
        </>
      )}
    </ChartCard>
  );
  // Spend is already in the store's cards.
  const adKeys: MetricKey[] = stores ? ["conversions_value", "conversions", "roas", "cost_per_conversion"] : ["cost", "conversions_value", "conversions", "roas", "cost_per_conversion"];
  const adCards = (
    <div className={`stat-grid ${stores ? "" : "five"}`}>
      {adKeys.map((k) => (
        <StatCard
          key={k}
          label={k === "cost" ? "Ad spend" : k === "conversions_value" ? "Conversion value" : k === "cost_per_conversion" ? "Cost per conversion" : METRICS[k].label}
          tone={k === "cost" ? "spend" : undefined}
          period={stores ? undefined : period}
          value={METRICS[k].fmt(t[k]?.current, currency)}
          exact={METRICS[k].fmt(t[k]?.current, currency)}
          change={t[k]}
          def={METRICS[k]}
          currency={currency}
          color={METRIC_COLOR[k]}
          compareLabel={against}
          tip={METRICS[k].tip}
          onClick={() => setMetric(k)}
          active={metric === k}
        />
      ))}
    </div>
  );
  const roas = toNum(t.roas?.current);
  const adHeadline =
    roas && toNum(t.conversions_value?.current) ? (
      <>
        Your ads returned <em>{METRICS.roas.fmt(roas, currency)}</em> on {METRICS.cost.fmt(t.cost?.current, currency)} of spend
      </>
    ) : (
      <>
        Your ads brought <em>{METRICS.conversions.fmt(t.conversions?.current, currency)}</em> conversions for {METRICS.cost.fmt(t.cost?.current, currency)}
      </>
    );

  return (
    <>
      {head}
      <div className={`stack ${loading ? "stale" : ""}`}>
        {notes}
        {campaign && (
          <Note tone="neutral" icon={<IconInfo />} title="Showing one campaign only" action={<button className="btn btn-secondary btn-sm" onClick={() => setCampaign("")}>Show all campaigns</button>}>
            Every card and chart on this page is filtered to one campaign.
          </Note>
        )}

        {storeNote}
        {stores ? (
          <>
            {storeTop(campaignCard)}
            <IntelligenceSummary workspaceId={workspaceId} page="overview" range={range} account={account} platform={platform} insights={insights} plain bodyOnly />
            <div className="section-head">
              <h2>
                Advertising <span>{platform ? PLATFORM_LABEL[platform as AdPlatform] : [...new Set((data.campaigns.accounts ?? []).map((a) => PLATFORM_LABEL[a.platform ?? "google_ads"]))].join(" and ")}</span>
              </h2>
              <Link href={workspaceHref(workspaceId, "campaigns")}>Open Advertising</Link>
            </div>
            {adCards}
            {trendCard}
          </>
        ) : (
          <>
            {hero(adHeadline)}
            {adCards}
            <div className={`ov-charts ads ${campaignCard ? "" : "one"}`}>
              {campaignCard}
              {trendCard}
            </div>
            {!campaign && <IntelligenceSummary workspaceId={workspaceId} page="overview" range={range} account={account} platform={platform} insights={insights} plain />}
          </>
        )}
        <GoalProgressCard workspaceId={workspaceId} compact canEdit={canEditGoals} />
        {!campaign && !account && <WebsiteStrip workspaceId={workspaceId} range={range} />}
        <p className="xsmall muted">
          <IconCursor size={12} style={{ verticalAlign: -2 }} /> {platform === "meta_ads" ? "Meta" : platform === "google_ads" ? "Google" : "Platform"}-reported figures for {fmtDay(range.start, true)} – {fmtDay(range.end, true)}, compared with{" "}
          {fmtDay(prevRange.start, true)} – {fmtDay(prevRange.end, true)} ({daysBetween(range.start, range.end)} days). Conversion value is what the ad platform assigns to conversions, not verified sales. Conversions are counted on the click date.
        </p>
      </div>
    </>
  );
}
