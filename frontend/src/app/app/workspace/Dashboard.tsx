"use client";

/*
 * Dashboard: "Is my Google Ads spend turning into conversions, and which campaign needs me?"
 * Layout: Classic strip (dashboard-design skill). Selected KPI tile drives the main chart
 * and the day / hour bars. What needs attention (flagged tiles, the attention strip and
 * flagged campaigns) comes from the insights engine (GET /metrics/insights), the same
 * rules as the Insights page and the ChatGPT tools.
 */

import Link from "next/link";
import { GoalProgressCard } from "./Goals";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, Change, Envelope, MetricRow, SummaryRow } from "@/lib/api";
import { addDays, daysBetween, fmtDay, iso, parseDay, titleCase, toNum, Value } from "@/lib/format";
import { groupSums, HEADLINE, MetricKey, metricOf, METRICS, SECONDARY } from "@/lib/metrics";
import { handleError } from "@/lib/session";
import { Bars, ShareList, Sparkline, TrendChart } from "@/components/charts";
import { IconAlert, IconArrowRight, IconCalendar, IconCheckCircle, IconInfo } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { InsightCampaign, Insights, Severity } from "@/lib/api";
import { SEVERITY_LABEL, useInsights } from "./Insights";
import { Chip, Delta, Note, Skeleton } from "@/components/ui";
import { workspaceHref } from "@/components/AppShell";

type Totals = Record<string, Change>;
type TrendEnv = Envelope<MetricRow> & { granularity?: string };

interface Payload {
  key: string;
  summary: Envelope<SummaryRow, Totals>;
  trend: TrendEnv;
  prevTrend: TrendEnv;
  campaigns: Envelope<MetricRow>;
  devices: Envelope<MetricRow>;
  weekdays: Envelope<MetricRow>;
  hours: Envelope<MetricRow>;
}

export function granularityFor(r: { start: string; end: string }): "day" | "week" | "month" {
  const d = daysBetween(r.start, r.end);
  return d <= 92 ? "day" : d <= 400 ? "week" : "month";
}

/** Every bucket in the range, so missing days read as gaps, not as a squeezed axis. */
function buckets(start: string, end: string, g: "day" | "week" | "month"): string[] {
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

function seriesOf(env: TrendEnv | undefined, start: string, end: string, g: "day" | "week" | "month", key: MetricKey) {
  const sums = groupSums((env?.results ?? []) as Record<string, unknown>[], (r) => String(r.period).slice(0, 10));
  return buckets(start, end, g).map((b) => {
    const s = sums.get(b);
    return { label: b, value: s ? metricOf(s, key) : null };
  });
}

function bucketLabel(g: "day" | "week" | "month") {
  return (s: string) =>
    g === "month"
      ? parseDay(s).toLocaleDateString(undefined, { month: "short", year: "2-digit" })
      : parseDay(s).toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function previousRange(r: Range) {
  const days = daysBetween(r.start, r.end);
  const end = addDays(parseDay(r.start), -1);
  return { start: iso(addDays(end, -(days - 1))), end: iso(end) };
}

const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function KpiTile({
  k,
  totals,
  currency,
  spark,
  selected,
  onSelect,
  flag,
}: {
  k: MetricKey;
  totals: Totals;
  currency: string | null;
  spark: (number | null)[];
  selected: boolean;
  onSelect: () => void;
  flag?: { severity: Severity; reason: string };
}) {
  const def = METRICS[k];
  const c = totals[k];
  const flagged = flag && (flag.severity === "critical" || flag.severity === "warning") ? flag : undefined;
  return (
    <div className={`kpi-cell ${flagged ? `flag-${flagged.severity}` : ""}`}>
      <button
        className={`kpi ${def.tone === "money" ? "money" : ""}`}
        aria-pressed={selected}
        onClick={onSelect}
        title={`${def.tip}\nExact: ${def.fmt(c?.current, currency)}${flagged ? `\n${SEVERITY_LABEL[flagged.severity]}: ${flagged.reason}` : ""}`}
      >
        <span className="kpi-label">
          <span className="truncate">{def.label}</span>
          {flagged && (
            <span className="kpi-flag">
              <IconAlert size={12} />
              <span className="kpi-flag-text">{flagged.severity === "critical" ? "Attention" : "Check"}</span>
            </span>
          )}
        </span>
        <span className="kpi-value">{def.short(c?.current, currency)}</span>
        <span className="kpi-foot">
          {c ? (
            <Delta
              current={c.current}
              previous={c.previous}
              changePct={c.change_pct}
              direction={def.direction}
              count={def.count}
              formatPrev={(v) => def.fmt(v, currency)}
            />
          ) : (
            <span className="delta neutral">—</span>
          )}
          <Sparkline values={spark} tone={selected ? def.tone : "muted"} width={64} height={20} />
        </span>
      </button>
    </div>
  );
}

function Card({ title, extra, children, foot }: { title: ReactNode; extra?: ReactNode; children: ReactNode; foot?: ReactNode }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        {extra}
      </div>
      <div className="card-body">{children}</div>
      {foot && <div className="card-foot">{foot}</div>}
    </section>
  );
}

function flagLabel(c: InsightCampaign, valueTracking: boolean): string {
  if (c.conversions === 0) return "No conversions";
  return valueTracking ? "Low ROAS" : "High cost / conv.";
}

/** The dashboard's call to action: what needs attention, and the way to Insights. */
function AttentionStrip({ workspaceId, insights }: { workspaceId: string; insights: Insights | null }) {
  const href = workspaceHref(workspaceId, "insights");
  if (!insights || insights.status !== "ok") {
    return (
      <section className="card attention-strip">
        <div className="small ink-2">{insights ? "Insights need one currency and some spend in the period." : "Checking what needs attention…"}</div>
        <Link className="btn btn-secondary" href={href}>
          Open insights <IconArrowRight />
        </Link>
      </section>
    );
  }
  const urgent = insights.alerts.filter((a) => a.severity === "critical" || a.severity === "warning");
  const top: Severity = urgent.some((a) => a.severity === "critical") ? "critical" : urgent.length ? "warning" : "good";
  const recs = insights.recommendations.length;
  const answered = insights.questions.filter((q) => q.status !== "unavailable").length;
  return (
    <section className={`card attention-strip sev-${top}`}>
      <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
        <span className={`icon-sq ${top === "critical" ? "bad" : top === "warning" ? "warn" : "good"}`}>{urgent.length ? <IconAlert /> : <IconCheckCircle />}</span>
        <div className="grow">
          <div style={{ fontWeight: 600 }}>
            {urgent.length ? `${urgent.length} thing${urgent.length === 1 ? " needs" : "s need"} your attention` : "Nothing urgent in this period"}
            {insights.headline && insights.headline.spend_without_conversions > 0 && !urgent.some((a) => a.id === "spend_without_conversions") && (
              <span style={{ color: "var(--down)", fontWeight: 500 }}> · {METRICS.cost.fmt(insights.headline.spend_without_conversions, insights.currency)} spent without conversions</span>
            )}
          </div>
          {urgent.length ? (
            <div className="attention-list">
              {urgent.slice(0, 3).map((a) => (
                <span key={a.id} className={`sev-${a.severity}`} title={a.detail}>
                  <i />
                  {urgent.length === 1 ? `${a.title}: ${a.detail}` : a.title}
                </span>
              ))}
            </div>
          ) : (
            <div className="small muted">
              {recs} recommendation{recs === 1 ? "" : "s"} and {answered} answered questions are ready.
            </div>
          )}
        </div>
      </div>
      <Link className={`btn ${urgent.length ? "btn-primary" : "btn-secondary"}`} href={href}>
        {urgent.length ? "See insights and fixes" : "Open insights"} <IconArrowRight />
      </Link>
    </section>
  );
}

export function Dashboard({
  workspaceId,
  range,
  setRange,
  account,
  setAccount,
  head,
  importing,
  canEditGoals = false,
}: {
  canEditGoals?: boolean;
  workspaceId: string;
  range: Range;
  setRange: (r: Range) => void;
  account: string;
  setAccount: (id: string) => void;
  head: ReactNode;
  importing: boolean;
}) {
  const [data, setData] = useState<Payload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [metric, setMetric] = useState<MetricKey>("conversions_value");
  const { data: insights } = useInsights(workspaceId, range, account);
  const latest = useRef("");

  const g = granularityFor(range);
  const key = `${range.start}|${range.end}|${account}`;

  useEffect(() => {
    latest.current = key;
    setLoading(true);
    const p = { start: range.start, end: range.end, account: account || undefined };
    const prev = { ...previousRange(range), account: account || undefined };
    const get = <E,>(path: string, params: Record<string, string | undefined>) => api.metrics<E>(workspaceId, path, params as never);
    Promise.all([
      get<Envelope<SummaryRow, Totals>>("summary", p),
      get<TrendEnv>("trend", { ...p, granularity: g }),
      get<TrendEnv>("trend", { ...prev, granularity: g }),
      get<Envelope<MetricRow>>("rank/campaigns", { ...p, limit: "8" }),
      get<Envelope<MetricRow>>("breakdown/device", p),
      get<Envelope<MetricRow>>("breakdown/day_of_week", p),
      get<Envelope<MetricRow>>("breakdown/hour", p),
    ])
      .then(([summary, trend, prevTrend, campaigns, devices, weekdays, hours]) => {
        if (latest.current !== key) return; // a newer request owns the screen
        setData({ key, summary, trend, prevTrend, campaigns, devices, weekdays, hours });
        setError(null);
      })
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load the dashboard.")))
      .finally(() => latest.current === key && setLoading(false));
  }, [workspaceId, key, g, range, account]);

  const def = METRICS[metric];
  const currency = data?.summary.currency ?? null;
  const totals = data?.summary.totals ?? null;

  const series = useMemo(() => (data ? seriesOf(data.trend, range.start, range.end, g, metric) : []), [data, range, g, metric]);
  const prevSeries = useMemo(() => {
    if (!data) return [];
    const pr = previousRange(range);
    return seriesOf(data.prevTrend, pr.start, pr.end, g, metric);
  }, [data, range, g, metric]);
  const sparks = useMemo(() => {
    const out: Partial<Record<MetricKey, (number | null)[]>> = {};
    if (data) for (const k of HEADLINE) out[k] = seriesOf(data.trend, range.start, range.end, g, k).map((p) => p.value);
    return out;
  }, [data, range, g]);

  // ---------- states ----------
  if (!data && error) {
    return (
      <>
        {head}
        <Note tone="bad" icon={<IconAlert />} title="Could not load the dashboard">
          {error}
        </Note>
      </>
    );
  }
  if (!data) {
    return (
      <>
        {head}
        <div className="stack">
          <div className="card" style={{ padding: 20 }}>
            <div className="kpis">
              {HEADLINE.map((k) => (
                <div key={k} className="kpi-cell" style={{ padding: 16 }}>
                  <Skeleton h={12} w={70} />
                  <div style={{ height: 10 }} />
                  <Skeleton h={28} w={110} />
                </div>
              ))}
            </div>
          </div>
          <div className="card" style={{ padding: 20 }}>
            <Skeleton h={240} />
          </div>
        </div>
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
  // Import state comes from the same summary as Data sources. A period that only
  // lacks settled conversions (last 14 days) is not "importing".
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
                  ? `The latest day with spend or impressions is ${fmtDay(s.last_activity, true)}.`
                  : importing
                    ? "The first days are still importing. This fills in within a few minutes."
                    : "No campaign activity has been imported for these accounts."}
              </p>
              {s.last_activity && (
                <button
                  className="btn btn-primary"
                  onClick={() =>
                    setRange({ preset: "custom", start: iso(addDays(parseDay(s.last_activity!), -29)), end: s.last_activity! })
                  }
                >
                  Show the 30 days up to {fmtDay(s.last_activity)} <IconArrowRight />
                </button>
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
            Amounts can&apos;t be added together. Pick one account to see its dashboard.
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
  const fresh = insights && insights.period.start === range.start && insights.period.end === range.end ? insights : null;
  const flags = fresh?.metric_flags ?? {};
  const valueTracking = fresh?.headline?.value_tracking ?? true;
  const wasting = new Map((fresh?.campaigns.wasting ?? []).map((c) => [`${c.account}-${c.campaign_id}`, c]));
  const unfinished = range.end >= iso(new Date());

  // Breakdowns follow the selected metric; share bars only make sense for additive ones.
  const shareKey: MetricKey = def.additive ? metric : "cost";
  const devices = [...groupSums(data.devices.results as Record<string, unknown>[], (r) => String(r.segment)).entries()]
    .map(([seg, sums]) => ({ seg, sums }))
    .sort((a, b) => (metricOf(b.sums, shareKey) ?? 0) - (metricOf(a.sums, shareKey) ?? 0));
  const weekdays = groupSums(data.weekdays.results as Record<string, unknown>[], (r) => String(r.segment));
  const hours = groupSums(data.hours.results as Record<string, unknown>[], (r) => String(r.segment));
  const best = [...weekdays.entries()].sort((a, b) => (metricOf(b[1], metric) ?? -1) - (metricOf(a[1], metric) ?? -1))[0];
  const flagged = wasting.size;

  return (
    <>
      {head}
      <div className={`stack ${loading ? "stale" : ""}`}>
        {notes}
        <AttentionStrip workspaceId={workspaceId} insights={fresh} />
        <section className="card">
          <div className="kpis">
            {HEADLINE.map((k) => (
              <KpiTile key={k} k={k} totals={t} currency={currency} spark={sparks[k] ?? []} selected={metric === k} onSelect={() => setMetric(k)} flag={flags[k]} />
            ))}
          </div>
          <div className="stats">
            {SECONDARY.map((k) => {
              const d = METRICS[k];
              const c = t[k];
              return (
                <button
                  key={k}
                  className="stat"
                  style={{ border: 0, borderRight: "1px solid var(--line)", background: metric === k ? "color-mix(in srgb, var(--accent) 6%, transparent)" : "transparent", textAlign: "left", cursor: "pointer" }}
                  onClick={() => setMetric(k)}
                  aria-pressed={metric === k}
                  title={d.tip}
                >
                  <span className="xsmall muted">{d.label}</span>
                  <span className="row" style={{ justifyContent: "space-between" }}>
                    <span className="stat-value">{d.short(c?.current, currency)}</span>
                    {c && <Delta current={c.current} previous={c.previous} changePct={c.change_pct} direction={d.direction} count={d.count} base="" formatPrev={(v) => d.fmt(v, currency)} />}
                  </span>
                </button>
              );
            })}
          </div>
        </section>

        <Card
          title={`${def.label} by ${g}`}
          extra={
            <div className="legend">
              <span>
                <i style={{ borderColor: def.tone === "money" ? "var(--money)" : "var(--accent)" }} />
                {fmtDay(range.start)} – {fmtDay(range.end)}
              </span>
              <span>
                <i className="dash" style={{ borderColor: "var(--muted)" }} />
                Period before
              </span>
            </div>
          }
        >
          <TrendChart
            points={series}
            previous={prevSeries}
            tone={def.tone}
            format={(v) => def.fmt(v, currency)}
            axisFormat={(v) => def.axis(v, currency)}
            labelFormat={bucketLabel(g)}
            unfinishedLast={unfinished}
          />
        </Card>

        <div className="grid-12">
          <div className="span-8">
            <Card
              title={
                <>
                  Top campaigns
                  {flagged > 0 && (
                    <Link href={workspaceHref(workspaceId, "insights")} style={{ textDecoration: "none" }}>
                      <Chip tone="warn" dot>
                        {flagged} wasting budget
                      </Chip>
                    </Link>
                  )}
                </>
              }
              foot={
                <>
                  <span className="xsmall muted">By spend</span>
                  <Link className="small" href={workspaceHref(workspaceId, "campaigns")}>
                    All campaigns →
                  </Link>
                </>
              }
            >
              <div className="table-wrap" style={{ margin: "0 -8px" }}>
                <table className="data">
                  <thead>
                    <tr>
                      <th>Campaign</th>
                      <th className="num">Spend</th>
                      <th className="num hide-sm">Conv.</th>
                      <th className="num hide-sm">Conv. value</th>
                      <th className="num">ROAS</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.campaigns.results.map((r) => {
                      const w = wasting.get(`${r.account}-${r.campaign_id}`);
                      const flag = w ? flagLabel(w, valueTracking) : null;
                      return (
                        <tr key={`${r.account}-${r.campaign_id}`} className={w ? `sev-row sev-${w.severity}` : ""} title={w?.reasons.join(" ")}>
                          <td className="name">
                            <span className="row" style={{ gap: 8 }}>
                              <span className="truncate">{String(r.campaign ?? r.campaign_id)}</span>
                              {flag && <Chip tone={w?.severity === "critical" ? "bad" : "warn"}>{flag}</Chip>}
                            </span>
                            <span className="cell-sub">{r.channel ? titleCase(String(r.channel)) : "—"}</span>
                          </td>
                          <td className="num">{METRICS.cost.fmt(r.cost, r.currency)}</td>
                          <td className="num hide-sm">{METRICS.conversions.short(r.conversions, r.currency)}</td>
                          <td className="num hide-sm">{METRICS.conversions_value.fmt(r.conversions_value, r.currency)}</td>
                          <td className="num">{METRICS.roas.fmt(r.roas, r.currency)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
          <div className="span-4 stack" style={{ alignContent: "start" }}>
            <GoalProgressCard workspaceId={workspaceId} compact canEdit={canEditGoals} />
            {s.results.length > 1 && (
              <Card title="Accounts" extra={<span className="xsmall muted">{METRICS[shareKey].label}</span>}>
                <ShareList
                  tone={METRICS[shareKey].tone}
                  items={s.results.map((r) => {
                    const v = toNum((r[shareKey] as Change | undefined)?.current);
                    return {
                      key: r.account,
                      label: (
                        <button className="btn-link" onClick={() => setAccount(r.account)} title="Show only this account">
                          {r.account_name ?? r.account}
                        </button>
                      ),
                      value: v ?? 0,
                      display: METRICS[shareKey].fmt(v, r.currency),
                    };
                  })}
                />
              </Card>
            )}
            <Card title="Devices" extra={<span className="xsmall muted">{METRICS[shareKey].label}</span>}>
              {devices.length ? (
                <ShareList
                  tone={METRICS[shareKey].tone}
                  items={devices.map(({ seg, sums }) => ({
                    key: seg,
                    label: titleCase(seg),
                    value: metricOf(sums, shareKey) ?? 0,
                    display: METRICS[shareKey].fmt(metricOf(sums, shareKey), currency),
                    title: `ROAS ${METRICS.roas.fmt(metricOf(sums, "roas"), currency)} · Cost / conv. ${METRICS.cost_per_conversion.fmt(metricOf(sums, "cost_per_conversion"), currency)}`,
                  }))}
                />
              ) : (
                <p className="small muted">No device data for this period yet.</p>
              )}
              {devices.length > 0 && (
                <div className="stack" style={{ gap: 6, marginTop: 14 }}>
                  {devices.slice(0, 3).map(({ seg, sums }) => (
                    <div key={seg} className="spread xsmall">
                      <span className="muted">{titleCase(seg)} ROAS</span>
                      <span className="tabular">{METRICS.roas.fmt(metricOf(sums, "roas"), currency)}</span>
                    </div>
                  ))}
                </div>
              )}
            </Card>
          </div>
          <div className="span-6">
            <Card
              title="Day of week"
              extra={best && metricOf(best[1], metric) !== null ? <span className="xsmall muted">Best {best[0].slice(0, 3)}</span> : undefined}
            >
              <Bars
                tone={def.tone}
                format={(v) => def.fmt(v, currency)}
                items={DAYS.map((d) => ({ key: d, label: d.slice(0, 3), value: weekdays.get(d) ? metricOf(weekdays.get(d)!, metric) : null }))}
              />
            </Card>
          </div>
          <div className="span-6">
            <Card title="Hour of day" extra={<span className="xsmall muted">Account time zone</span>}>
              <Bars
                tone={def.tone}
                format={(v) => def.fmt(v, currency)}
                items={Array.from({ length: 24 }, (_, h) => ({
                  key: String(h),
                  label: h % 6 === 0 ? String(h).padStart(2, "0") : "",
                  value: hours.get(String(h)) ? metricOf(hours.get(String(h))!, metric) : null,
                }))}
              />
            </Card>
          </div>
        </div>
        <p className="xsmall muted">
          Google-reported figures for {fmtDay(range.start, true)} – {fmtDay(range.end, true)}, compared with the {daysBetween(range.start, range.end)} days before. Conversions are counted on the click date.
        </p>
      </div>
    </>
  );
}

