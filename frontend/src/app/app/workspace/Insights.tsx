"use client";

/*
 * Insights: "What's working, what's not and what to do next?"
 *
 * Layout (Dec 2026 redesign, from the person's mockup): four count cards (review items,
 * answered questions, questions that need data, spend at issue), an executive summary
 * with the period's headline numbers and a conversion value trend, recommended next steps
 * (every alert and recommendation, most urgent first, evidence one click away), where to
 * focus (insights by area and by priority), an ask bar, then the campaign verdicts, the
 * business questions and how insights are worked out.
 *
 * Everything comes from GET /metrics/insights, the same rule-based engine the ChatGPT
 * tools use, so the two never disagree. Nothing here is invented: a question that needs
 * Shopify or another source says so instead of showing zero.
 */

import Link from "next/link";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, Basis, Confidence, Envelope, InsightCampaign, InsightQuestion, InsightRecord, Insights, MetricRow, Severity } from "@/lib/api";
import { addDays, fmtDay, iso, parseDay, titleCase } from "@/lib/format";
import { MetricKey, METRICS } from "@/lib/metrics";
import { bucketLabel, bucketTooltip, granularityFor, seriesOf } from "@/lib/periods";
import { handleError } from "@/lib/session";
import {
  IconArrowRight,
  IconBulb,
  IconCalendar,
  IconCheckCircle,
  IconChevronDown,
  IconDatabase,
  IconInfo,
  IconLock,
  IconSearch,
  IconSpark,
  IconTarget,
  IconTrend,
  IconWallet,
} from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { ProNote } from "@/components/ProGate";
import { usePlan } from "@/lib/plan";
import { Chip, Note, Tone } from "@/components/ui";
import { ChartCard, Donut, LineChart, Slice } from "@/components/viz";
import { ErrorState, LoadingState } from "@/components/states";
import { workspaceHref } from "@/components/AppShell";
import { AskPanel } from "./Summary";

export const SEVERITY_TONE: Record<Severity, Tone> = {
  critical: "bad",
  warning: "warn",
  opportunity: "busy",
  info: "neutral",
  good: "good",
  none: "neutral",
};

export const SEVERITY_LABEL: Record<Severity, string> = {
  critical: "Priority attention",
  warning: "Worth a look",
  opportunity: "Opportunity",
  info: "Info",
  good: "Looks good",
  none: "",
};

const SEV_ORDER: Severity[] = ["critical", "warning", "opportunity", "info", "good", "none"];

export function useInsights(workspaceId: string, range: Range, account: string, reload = 0, skip = false, platform = "") {
  const [data, setData] = useState<Insights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef("");
  const key = `${range.start}|${range.end}|${account}|${reload}|${platform}`;
  useEffect(() => {
    if (skip) return;
    latest.current = key;
    setLoading(true);
    api
      .metrics<Insights>(workspaceId, "insights", { start: range.start, end: range.end, account: account || undefined, platform: platform || undefined })
      .then((d) => {
        if (latest.current !== key) return;
        setData(d);
        setError(null);
      })
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load insights.")))
      .finally(() => latest.current === key && setLoading(false));
  }, [workspaceId, key, range.start, range.end, account, skip, platform]);
  return { data, loading, error };
}

/** The conversion value (or conversions) trend for the executive summary. */
function useTrend(workspaceId: string, range: Range, account: string, enabled: boolean) {
  const [rows, setRows] = useState<{ key: string; rows: Record<string, unknown>[] } | null>(null);
  const g = granularityFor(range);
  const key = `${range.start}|${range.end}|${account}|${g}`;
  useEffect(() => {
    if (!enabled) return;
    let live = true;
    api
      .metrics<Envelope<MetricRow>>(workspaceId, "trend", { start: range.start, end: range.end, account: account || undefined, granularity: g })
      .then((d) => live && setRows({ key, rows: d.results as Record<string, unknown>[] }))
      .catch(() => live && setRows({ key, rows: [] }));
    return () => {
      live = false;
    };
  }, [workspaceId, key, enabled, range.start, range.end, account, g]);
  return rows && rows.key === key ? rows.rows : null;
}

// ---------- labels ----------

const CONFIDENCE_LABEL: Record<Confidence, string> = { high: "High confidence", medium: "Medium confidence", low: "Low confidence" };
const CONFIDENCE_TONE: Record<Confidence, Tone> = { high: "good", medium: "warn", low: "warn" };
const BASIS_LABEL: Record<Basis, string> = {
  target: "vs your target",
  account_average: "vs account average",
  previous_period: "vs previous period",
  threshold: "fixed threshold",
  observed: "observed",
};

/** The area of the business an insight is about: drives the icon and "Where to focus". */
type Area = "advertising" | "performance" | "tracking" | "budget" | "goals";
const AREAS: { id: Area; label: string; color: string; icon: ReactNode }[] = [
  { id: "advertising", label: "Advertising", color: "var(--c-spend)", icon: <IconSearch size={20} /> },
  { id: "performance", label: "Performance", color: "var(--c-traffic)", icon: <IconTrend size={20} /> },
  { id: "tracking", label: "Tracking", color: "var(--c-conv)", icon: <IconTarget size={20} /> },
  { id: "budget", label: "Budget", color: "var(--s5)", icon: <IconWallet size={20} /> },
  { id: "goals", label: "Goals & setup", color: "var(--c-growth)", icon: <IconBulb size={20} /> },
];
const AREA = Object.fromEntries(AREAS.map((a) => [a.id, a])) as Record<Area, (typeof AREAS)[number]>;

function areaOf(r: InsightRecord): Area {
  const id = r.id;
  if (/sync_failed|no_conversions$|tracking|map_conversions/.test(id)) return "tracking";
  if (/budget/.test(id)) return "budget";
  if (/set_target/.test(id)) return "goals";
  if (/_down$|_up$|spend_up_return_down|investigate_growth|below_|above_|spend_without_conversions/.test(id)) return "performance";
  return "advertising";
}

/** Priority bands for "Insights by priority". */
type Band = "high" | "medium" | "low";
const BANDS: { id: Band; label: string; color: string; sev: Severity[] }[] = [
  { id: "high", label: "High priority", color: "var(--c-decline)", sev: ["critical", "warning"] },
  { id: "medium", label: "Opportunities", color: "var(--c-conv)", sev: ["opportunity"] },
  { id: "low", label: "For information", color: "var(--s-other)", sev: ["info", "good", "none"] },
];

function money(v: number | null | undefined, cur: string | null) {
  return METRICS.cost.fmt(v ?? null, cur);
}

function effOf(c: { roas: number | null; cost_per_conversion: number | null }, valueTracking: boolean, cur: string | null) {
  return valueTracking ? METRICS.roas.fmt(c.roas, cur) : METRICS.cost_per_conversion.fmt(c.cost_per_conversion, cur);
}

/** Keeps the period and account when a next step opens another page. */
function keepParams(range: Range, account: string) {
  let s = range.preset === "custom" ? `&range=custom&start=${range.start}&end=${range.end}` : range.preset === "last30" ? "" : `&range=${range.preset}`;
  if (account) s += `&account=${encodeURIComponent(account)}`;
  return s;
}

const LEVEL_OF_REPORT: Record<string, { level: string; label: string }> = {
  keywords: { level: "keywords", label: "Open keywords" },
  search_terms: { level: "search_terms", label: "Open search terms" },
  products: { level: "products", label: "Open products" },
};

/** Where the "next step" button goes, from the insight's link. */
function nextLink(r: InsightRecord, workspaceId: string, keep: string): { href: string; label: string } | null {
  const l = r.link;
  if (!l) return null;
  if (l.tab === "campaigns") {
    if (l.campaign && r.entity.account) return { href: workspaceHref(workspaceId, "campaigns", `&campaign=${encodeURIComponent(`${r.entity.account}~${l.campaign}`)}${keep}`), label: "Open campaign" };
    return { href: workspaceHref(workspaceId, "campaigns", keep), label: "Open campaigns" };
  }
  if (l.tab === "reports") {
    const lv = LEVEL_OF_REPORT[String(l.report ?? "")];
    if (lv) return { href: workspaceHref(workspaceId, "campaigns", `&level=${lv.level}${keep}`), label: lv.label };
    return { href: workspaceHref(workspaceId, "reports", keep), label: "Open reports" };
  }
  if (l.tab === "data") return { href: workspaceHref(workspaceId, "data"), label: "Open integrations" };
  if (l.tab === "settings") return { href: workspaceHref(workspaceId, "settings", "&section=goals"), label: "Open business goals" };
  return null;
}

// ---------- pieces ----------

/** Change against the previous period, coloured by whether up is good. */
export function Pct({ p, direction }: { p: number | null | undefined; direction: "up" | "down" | "neutral" }) {
  if (p === null || p === undefined) return <span className="delta-pill neutral">no earlier data</span>;
  const flat = Math.abs(p) < 0.05;
  const tone = flat || direction === "neutral" ? "neutral" : (direction === "up") === p > 0 ? "good" : "bad";
  return (
    <span className={`delta-pill ${tone}`} title="vs the previous period of the same length">
      {flat ? "→" : p > 0 ? "↑" : "↓"} {Math.abs(p).toLocaleString(undefined, { maximumFractionDigits: 1 })}%
    </span>
  );
}

function CountCard({ icon, label, value, sub, tint, onClick, title }: { icon: ReactNode; label: string; value: string; sub: string; tint: string; onClick?: () => void; title?: string }) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag className="count-card" style={{ ["--tint" as string]: tint }} onClick={onClick} title={title}>
      <span className="count-card-label">
        <span className="count-card-icon">{icon}</span>
        {label}
      </span>
      <span className="count-card-value">{value}</span>
      <span className="count-card-sub">{sub}</span>
    </Tag>
  );
}

/** What sits behind one insight: next step, evidence, confidence, basis and limits. */
function Evidence({ r, next }: { r: InsightRecord; next: { href: string; label: string } | null }) {
  return (
    <div className="istep-body">
      {r.action && (
        <div className="istep-next">
          <span className="istep-next-label">Next step</span>
          <span className="grow">{r.action}</span>
          {next && (
            <Link className="btn btn-secondary btn-sm" href={next.href}>
              {next.label} <IconArrowRight size={14} />
            </Link>
          )}
        </div>
      )}
      {!r.action && next && (
        <div>
          <Link className="btn btn-secondary btn-sm" href={next.href}>
            {next.label} <IconArrowRight size={14} />
          </Link>
        </div>
      )}
      {r.impact?.text && <div className="small ink-2">{r.impact.text}</div>}
      {(r.evidence.length > 0 || r.items.length > 0) && (
        <div>
          <div className="istep-section">Evidence</div>
          <ul className="rec-items">
            {r.evidence.map((e, i) => (
              <li key={`e${i}`}>
                <span className="truncate">
                  {e.label}
                  {e.status && e.status !== "ENABLED" ? ` (${titleCase(e.status)})` : ""}
                </span>
                <span className="tabular">{e.value}</span>
              </li>
            ))}
            {r.items.map((it, i) => (
              <li key={`i${i}`}>
                <span className="truncate">{it.label}</span>
                <span className="xsmall muted tabular">{it.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="irow-meta xsmall muted">
        <span title="How much data supports this" className={r.confidence === "low" ? "warn-ink" : undefined}>
          {CONFIDENCE_LABEL[r.confidence]}
        </span>
        <span title={r.target ? `${r.target.label}: ${r.target.value}` : undefined}>Judged {BASIS_LABEL[r.basis]}</span>
        <span>
          {fmtDay(r.period.start)} – {fmtDay(r.period.end, true)}
        </span>
        <span>Source: {r.source}</span>
      </div>
      {r.limitations.length > 0 && (
        <ul className="irow-limits xsmall muted">
          {r.limitations.map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** One recommended next step: icon, title, why, tags and the money at issue; opens to evidence. */
function StepRow({ r, cur, next, defaultOpen = false }: { r: InsightRecord; cur: string | null; next: { href: string; label: string } | null; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const area = AREA[areaOf(r)];
  const amount = r.impact && r.impact.amount !== null ? r.impact : null;
  const historical = r.entity.status && r.entity.status !== "ENABLED";
  return (
    <article className={`istep sev-${r.severity} ${open ? "open" : ""}`} style={{ ["--tint" as string]: area.color }}>
      <button className="istep-head" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="istep-icon">{area.icon}</span>
        <span className="grow istep-text">
          <span className="istep-title">{r.title}</span>
          <span className="istep-why">{r.why || r.detail}</span>
          <span className="istep-tags">
            <span className="tag">{area.label}</span>
            {r.severity !== "none" && r.severity !== "info" && (
              <Chip tone={SEVERITY_TONE[r.severity]} dot={r.severity === "critical"}>
                {r.severity === "critical" ? "Action needed" : SEVERITY_LABEL[r.severity]}
              </Chip>
            )}
            {r.confidence !== "high" && <Chip tone={CONFIDENCE_TONE[r.confidence]}>{CONFIDENCE_LABEL[r.confidence]}</Chip>}
            {historical && <span className="tag" title="This campaign is not running now: shown as history">Historical</span>}
          </span>
        </span>
        {amount ? (
          <span className="istep-impact" title={amount.text}>
            <strong>
              {amount.kind === "estimated_excess" ? "≈ " : ""}
              {money(amount.amount, cur)}
            </strong>
            <span className="xsmall muted">{amount.kind === "observed_spend" ? "Spend, no conv." : amount.kind === "estimated_excess" ? "Est. excess spend" : "Opportunity"}</span>
          </span>
        ) : r.impact?.kind === "opportunity" ? (
          <span className="istep-impact good" title={r.impact.text}>
            <strong>Upside</strong>
            <span className="xsmall muted">Not estimated</span>
          </span>
        ) : null}
        <IconChevronDown size={18} className="qa-chev" />
      </button>
      {open && <Evidence r={r} next={next} />}
    </article>
  );
}

function CampaignTable({
  rows,
  kind,
  cur,
  valueTracking,
  hrefOf,
}: {
  rows: InsightCampaign[];
  kind: "top" | "wasting";
  cur: string | null;
  valueTracking: boolean;
  hrefOf: (c: InsightCampaign) => string;
}) {
  return (
    <div className="table-wrap" style={{ margin: "0 -8px" }}>
      <table className="data">
        <thead>
          <tr>
            <th>Campaign</th>
            <th className="num">Spend</th>
            <th className="num hide-sm">Conv.</th>
            <th className="num">{valueTracking ? "ROAS" : "Cost / conv."}</th>
            {kind === "wasting" && <th className="num" title="Spend without conversions, or the estimated spend above the target or average">At issue</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((c) => (
            <tr key={`${c.account}-${c.campaign_id}`} className={kind === "wasting" ? `sev-row sev-${c.severity}` : ""}>
              <td className="name">
                <span className="row" style={{ gap: 8 }}>
                  <Link className="truncate cell-link" href={hrefOf(c)}>
                    {c.campaign}
                  </Link>
                  {!c.active && <span className="status-chip">{titleCase(c.status)}</span>}
                  {c.confidence === "low" && <Chip tone="warn" title="Too few conversions or clicks for a firm conclusion">Low confidence</Chip>}
                  {kind === "top" && c.budget_limited && (
                    <Chip tone="busy" title={`Loses ${Math.round((c.search_budget_lost_impression_share ?? 0) * 100)}% of Search impressions to budget`}>
                      Budget-limited
                    </Chip>
                  )}
                </span>
                <span className="cell-sub">{kind === "wasting" ? c.reasons.join(" ") : `${c.channel ? titleCase(c.channel) : "—"} · ${Math.round(c.share_of_spend * 100)}% of spend`}</span>
              </td>
              <td className="num">{money(c.cost, cur)}</td>
              <td className="num hide-sm">{METRICS.conversions.short(c.conversions, cur)}</td>
              <td className="num">{effOf(c, valueTracking, cur)}</td>
              {kind === "wasting" && (
                <td className="num" style={{ color: "var(--c-decline)", fontWeight: 600 }}>
                  {money(c.wasted, cur)}
                  <span className="cell-sub">{c.issue === "no_conversions" ? "no conversions" : "estimate"}</span>
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function QuestionItem({ q, sources, open, onToggle }: { q: InsightQuestion; sources: Insights["sources"]; open: boolean; onToggle: () => void }) {
  const unavailable = q.status === "unavailable";
  const names = q.missing.map((m) => sources.find((s) => s.id === m)?.name ?? m);
  return (
    <div className={`qa ${unavailable ? "qa-off" : `sev-${q.priority}`} ${open ? "open" : ""}`}>
      <button className="qa-head" onClick={onToggle} aria-expanded={open}>
        <span className="grow">
          <span className="qa-q">{q.question}</span>
          {!open && !unavailable && q.answer && <span className="qa-preview">{q.answer}</span>}
        </span>
        <span className="row" style={{ gap: 6, flex: "none" }}>
          {unavailable ? (
            <Chip tone="neutral" title={q.note ?? undefined}>
              <IconLock size={12} /> Needs {names.join(" + ")}
            </Chip>
          ) : q.priority !== "info" && q.priority !== "none" ? (
            <Chip tone={SEVERITY_TONE[q.priority]} dot={q.priority === "critical"}>
              {SEVERITY_LABEL[q.priority]}
            </Chip>
          ) : null}
          <IconChevronDown size={16} className="qa-chev" />
        </span>
      </button>
      {open && (
        <div className="qa-body">
          <div className="xsmall muted">{q.section}</div>
          {unavailable ? (
            <div className="small muted">
              {q.note} <span className="ink-2">{q.hint}.</span>
            </div>
          ) : (
            <>
              <div className="small">{q.answer}</div>
              {q.details.length > 0 && (
                <ul className="qa-details">
                  {q.details.map((d, i) => (
                    <li key={i} className={d.severity ? `sev-${d.severity}` : ""}>
                      <span className="grow">
                        <span className="truncate" style={{ display: "block" }}>
                          {d.label}
                        </span>
                        {d.sub && <span className="xsmall muted">{d.sub}</span>}
                      </span>
                      <span className="tabular" style={{ textAlign: "right" }}>
                        {d.value}
                        {d.change !== undefined && d.change !== null && (
                          <span className="xsmall muted" style={{ display: "block" }}>
                            {d.change >= 0 ? "+" : ""}
                            {Math.round(d.change)}%
                          </span>
                        )}
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {q.note && <div className="xsmall muted">{q.note}</div>}
            </>
          )}
        </div>
      )}
    </div>
  );
}

function AskBar({ workspaceId, range, account }: { workspaceId: string; range: Range; account: string }) {
  return (
    <section className="card ask-strip" style={{ display: "grid", gap: 12 }}>
      <div className="row" style={{ gap: 14 }}>
        <span className="ask-strip-icon">
          <IconSpark size={22} />
        </span>
        <div className="ask-strip-text">
          <h2>Ask a business question</h2>
          <span className="small muted">Answered here from this workspace&apos;s data, for the period above.</span>
        </div>
      </div>
      <AskPanel workspaceId={workspaceId} page="insights" range={range} account={account} autoFocus={false} />
    </section>
  );
}

// ---------- the page ----------

type QFilter = "answered" | "unavailable" | "all";
const STEPS_SHOWN = 5;
const QUESTIONS_SHOWN = 8;

export function InsightsView({
  workspaceId,
  range,
  setRange,
  account,
  setAccount,
  head,
  importing,
}: {
  workspaceId: string;
  range: Range;
  setRange: (r: Range) => void;
  account: string;
  setAccount: (id: string) => void;
  head: ReactNode;
  importing: boolean;
}) {
  const { full } = usePlan().plan;
  const [reload, setReload] = useState(0);
  const { data, loading, error } = useInsights(workspaceId, range, account, reload);
  const ok = data?.status === "ok" && !!data.headline;
  const trendRows = useTrend(workspaceId, range, account, ok);
  const [qf, setQf] = useState<QFilter>("answered");
  const [allQs, setAllQs] = useState(false);
  const [openQs, setOpenQs] = useState<Set<string>>(new Set());
  const [allSteps, setAllSteps] = useState(false);
  const [areaFilter, setAreaFilter] = useState<Area | null>(null);
  const [bandFilter, setBandFilter] = useState<Band | null>(null);
  const keep = keepParams(range, account);

  const toggleQ = (id: string) =>
    setOpenQs((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  // Alerts and recommendations as one list, most urgent first (stable within a severity).
  const steps = useMemo(() => {
    if (!data) return [];
    const seen = new Set<string>();
    const all = [...data.alerts, ...data.recommendations].filter((r) => r.severity !== "none" && !seen.has(r.id) && seen.add(r.id));
    return all.map((r, i) => ({ r, i })).sort((a, b) => SEV_ORDER.indexOf(a.r.severity) - SEV_ORDER.indexOf(b.r.severity) || a.i - b.i).map((x) => x.r);
  }, [data]);

  const questions = useMemo(() => {
    const qs = data?.questions ?? [];
    return qf === "all" ? qs : qf === "answered" ? qs.filter((q) => q.status !== "unavailable") : qs.filter((q) => q.status === "unavailable");
  }, [data, qf]);

  const trend = useMemo(() => {
    if (!trendRows || !data?.headline) return null;
    const metric: MetricKey = data.headline.value_tracking ? "conversions_value" : "conversions";
    const s = seriesOf(trendRows, range.start, range.end, granularityFor(range), metric);
    return { metric, ...s };
  }, [trendRows, data, range]);

  const scrollTo = (id: string) => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "start" });

  if (!data && error) {
    return (
      <>
        {head}
        <ErrorState title="Could not load insights" message={error} onRetry={() => setReload((n) => n + 1)} />
      </>
    );
  }
  if (!data) {
    return (
      <>
        {head}
        <LoadingState variant="page" label="Loading insights" />
      </>
    );
  }

  if (data.status === "mixed_currency") {
    return (
      <>
        {head}
        <Note tone="neutral" icon={<IconInfo />} title="These accounts use different currencies">
          Insights compare spend across campaigns, so they need one currency. Pick one account:
          <span className="row wrap" style={{ gap: 6, marginTop: 8 }}>
            {data.accounts.map((a) => (
              <button key={a.id} className="btn btn-secondary btn-sm" onClick={() => setAccount(a.id)}>
                {a.name ?? a.id}
              </button>
            ))}
          </span>
        </Note>
      </>
    );
  }
  if (data.status === "no_data" || !data.headline) {
    return (
      <>
        {head}
        <section className="card">
          <div className="empty">
            <span className="icon-sq lg">
              <IconCalendar size={20} />
            </span>
            <h2>No ad activity in this period</h2>
            <p>
              {importing
                ? "History is still importing. Insights appear as soon as the first days are in."
                : data.last_activity
                  ? `The last day with spend was ${fmtDay(data.last_activity, true)}, so your campaigns look paused or out of budget since then. Nothing here means zero results: there was simply no activity to judge.`
                  : "Insights need spend in the selected period."}
            </p>
            {data.last_activity && full && (
              <button
                className="btn btn-primary"
                onClick={() =>
                  setRange({
                    preset: "custom",
                    start: data.suggested_period?.start ?? iso(addDays(parseDay(data.last_activity!), -29)),
                    end: data.suggested_period?.end ?? data.last_activity!,
                  })
                }
              >
                Show the last active 30 days (to {fmtDay(data.last_activity)}) <IconArrowRight />
              </button>
            )}
          </div>
        </section>
      </>
    );
  }

  const h = data.headline;
  const cur = data.currency;
  const ch = h.changes;
  const reviewCount = steps.filter((r) => r.severity === "critical" || r.severity === "warning").length;
  const answered = data.questions.filter((q) => q.status !== "unavailable").length;
  const needsData = data.questions.length - answered;
  const atIssue = h.spend_without_conversions + h.estimated_excess;
  const g = granularityFor(range);
  const tdef = trend ? METRICS[trend.metric] : null;

  const filtered = steps.filter((r) => (!areaFilter || areaOf(r) === areaFilter) && (!bandFilter || BANDS.find((b) => b.id === bandFilter)!.sev.includes(r.severity)));
  const shown = allSteps || areaFilter || bandFilter ? filtered : filtered.slice(0, STEPS_SHOWN);

  const areaSlices: Slice[] = AREAS.map((a) => {
    const n = steps.filter((r) => areaOf(r) === a.id).length;
    return { key: a.id, label: a.label, value: n, color: a.color, display: `${n} insight${n === 1 ? "" : "s"}` };
  }).filter((s) => s.value > 0);
  const bandCounts = BANDS.map((b) => ({ ...b, n: steps.filter((r) => b.sev.includes(r.severity)).length }));
  const bandMax = Math.max(1, ...bandCounts.map((b) => b.n));
  const judged =
    data.judged_against === "target" && data.target_used
      ? `your target of ${data.target_used.name === "target_roas" ? `${METRICS.roas.fmt(data.target_used.value, cur)} ROAS` : `${money(data.target_used.value, cur)} per conversion`}`
      : null;
  const campaignHref = (c: InsightCampaign) => workspaceHref(workspaceId, "campaigns", `${c.campaign_id !== null ? `&campaign=${encodeURIComponent(`${c.account}~${c.campaign_id}`)}` : ""}${keep}`);

  return (
    <>
      {head}
      <div className={`stack ${loading ? "stale" : ""}`}>
        {(importing || data.data_quality.status === "pending") && (
          <Note tone="busy" icon={<IconInfo />} title="History is still importing">
            Insights for older days may change until it finishes.
          </Note>
        )}
        {data.limited && (
          <ProNote title={data.limited.hidden ? `${data.limited.hidden} more insight${data.limited.hidden === 1 ? "" : "s"} with Pro` : "Pro answers more"}>
            {data.limited.hidden ? "Free shows the most urgent ones. " : ""}Pro also answers {data.limited.questions} business questions on this page.
          </ProNote>
        )}

        <div className="stat-grid">
          <CountCard
            icon={<IconSpark size={20} />}
            label="Review items"
            value={String(reviewCount)}
            sub={reviewCount ? "Need your attention" : "Nothing urgent"}
            tint="var(--c-growth)"
            onClick={() => {
              setBandFilter(reviewCount ? "high" : null);
              setAreaFilter(null);
              scrollTo("next-steps");
            }}
            title="Insights marked priority attention or worth a look. Click to list them."
          />
          {!data.limited && (
            <>
          <CountCard
            icon={<IconCheckCircle size={20} />}
            label="Answered"
            value={String(answered)}
            sub="Business questions"
            tint="var(--c-growth)"
            onClick={() => {
              setQf("answered");
              scrollTo("questions");
            }}
          />
          <CountCard
            icon={<IconDatabase size={20} />}
            label="Needs data"
            value={String(needsData)}
            sub="Questions need another source"
            tint="var(--c-conv)"
            onClick={() => {
              setQf("unavailable");
              scrollTo("questions");
            }}
            title="Questions that need Shopify, Google Analytics or another source that isn't connected yet."
          />
            </>
          )}
          <CountCard
            icon={<IconWallet size={20} />}
            label="Spend at issue"
            value={atIssue > 0 ? money(atIssue, cur) : "None"}
            sub={atIssue > 0 ? "Behind the recommended actions" : "Nothing over the thresholds"}
            tint="var(--c-traffic)"
            title={`Spend without conversions (${money(h.spend_without_conversions, cur)}) plus the estimated spend above ${judged ?? "the account average"} (${money(h.estimated_excess, cur)}). Past spend, not a guaranteed saving.`}
          />
        </div>

        <div className="grid-12">
          <section className="card span-6 exec-card">
            <div className="card-head">
              <h2>
                <IconSpark size={20} style={{ color: "var(--accent)" }} /> Executive summary
              </h2>
            </div>
            <div className="card-body stack" style={{ gap: 14 }}>
              <p className="exec-text">{h.summary}</p>
              <div className="exec-stats">
                <div>
                  <span className="xsmall muted">Spend</span>
                  <strong>{money(h.cost, cur)}</strong>
                  <Pct p={ch.cost} direction="neutral" />
                </div>
                <div>
                  <span className="xsmall muted">{h.value_tracking ? "Conv. value" : "Cost / conv."}</span>
                  <strong>{h.value_tracking ? money(h.conversions_value, cur) : METRICS.cost_per_conversion.fmt(h.cost_per_conversion, cur)}</strong>
                  <Pct p={h.value_tracking ? ch.conversions_value : ch.cost_per_conversion} direction={h.value_tracking ? "up" : "down"} />
                </div>
                <div>
                  <span className="xsmall muted">Conversions</span>
                  <strong>{METRICS.conversions.short(h.conversions, cur)}</strong>
                  <Pct p={ch.conversions} direction="up" />
                </div>
              </div>
              <div className="exec-meta xsmall muted">
                <span>
                  {fmtDay(data.period.start, true)} – {fmtDay(data.period.end, true)}, compared with the previous {Math.round((parseDay(data.period.end).getTime() - parseDay(data.period.start).getTime()) / 86_400_000) + 1} days.
                </span>
                {judged ? (
                  <span>
                    Judged against {judged}. <Link href={workspaceHref(workspaceId, "settings", "&section=goals")}>Edit target</Link>
                  </span>
                ) : (
                  <span>
                    Judged against the account average. <Link href={workspaceHref(workspaceId, "settings", "&section=goals")}>Set a target</Link>
                  </span>
                )}
                {data.sample && data.sample.lag_days > 0 && <span>Conversions from the last {data.sample.lag_days} days may still be added by Google.</span>}
              </div>
            </div>
          </section>
          <div className="span-6">
            <ChartCard
              title={h.value_tracking ? "Conversion value trend" : "Conversions trend"}
              subtitle={`Platform-reported, by ${g}`}
              csv={() => ({ headers: ["Period", tdef?.label ?? ""], rows: trend ? trend.labels.map((l, i) => [l, trend.values[i]]) : [] })}
            >
              {(big) =>
                trend && tdef ? (
                  <LineChart
                    labels={trend.labels}
                    series={[{ key: "cur", label: tdef.label, color: h.value_tracking ? "var(--c-growth)" : "var(--c-conv)", values: trend.values }]}
                    format={(v) => tdef.fmt(v, cur)}
                    axisFormat={(v) => tdef.axis(v, cur)}
                    labelFormat={bucketLabel(g)}
                    tooltipLabel={bucketTooltip(g)}
                    height={big ? 460 : 210}
                  />
                ) : (
                  <div className="skeleton" style={{ height: 210, borderRadius: 10 }} aria-label="Loading the trend" />
                )
              }
            </ChartCard>
          </div>
        </div>

        {data.sample && !data.sample.enough && (
          <Note tone="warn" icon={<IconInfo />} title="Too little data for firm conclusions">
            {data.sample.note} Insights below are labelled low confidence; none of them shows a loss.
          </Note>
        )}

        <div className="grid-12">
          <section className="card span-8" id="next-steps">
            <div className="card-head">
              <div>
                <h2>Recommended next steps</h2>
                <div className="xsmall muted">Most urgent first. Click a step for its evidence and limits. Nothing is changed in your account.</div>
              </div>
              {(areaFilter || bandFilter) ? (
                <button
                  className="btn-link small"
                  onClick={() => {
                    setAreaFilter(null);
                    setBandFilter(null);
                  }}
                >
                  Show all {steps.length}
                </button>
              ) : (
                steps.length > STEPS_SHOWN && (
                  <button className="btn-link small" onClick={() => setAllSteps(!allSteps)}>
                    {allSteps ? "Show fewer" : `See all ${steps.length} insights`} <IconArrowRight size={14} />
                  </button>
                )
              )}
            </div>
            <div className="card-body">
              {(areaFilter || bandFilter) && (
                <div className="row wrap" style={{ gap: 6, marginBottom: 10 }}>
                  <span className="xsmall muted">Showing</span>
                  {areaFilter && <Chip tone="neutral">{AREA[areaFilter].label}</Chip>}
                  {bandFilter && <Chip tone="neutral">{BANDS.find((b) => b.id === bandFilter)!.label}</Chip>}
                  <span className="xsmall muted">· {filtered.length} of {steps.length}</span>
                </div>
              )}
              {shown.length ? (
                <div className="istep-list">
                  {shown.map((r, i) => (
                    <StepRow key={r.id} r={r} cur={cur} next={nextLink(r, workspaceId, keep)} defaultOpen={i === 0 && (r.severity === "critical" || r.severity === "warning")} />
                  ))}
                </div>
              ) : (
                <div className="row small muted" style={{ padding: "12px 0" }}>
                  <IconCheckCircle style={{ color: "var(--c-growth)" }} />
                  Nothing stands out: performance is within the normal ranges.
                </div>
              )}
            </div>
          </section>

          <section className="card span-4 focus-card">
            <div className="card-head">
              <div>
                <h2>Where to focus</h2>
                <div className="xsmall muted">Click an area or a priority to filter the steps</div>
              </div>
            </div>
            <div className="card-body stack" style={{ gap: 18 }}>
              {areaSlices.length ? (
                <Donut
                  items={areaSlices}
                  center={String(steps.length)}
                  centerLabel={steps.length === 1 ? "Insight" : "Insights"}
                  size={168}
                  pickLabel="Click to filter"
                  onPick={(k) => {
                    setAreaFilter(areaFilter === k ? null : (k as Area));
                    scrollTo("next-steps");
                  }}
                />
              ) : (
                <p className="small muted">No insights in this period.</p>
              )}
              <div className="focus-bands">
                <h3>Insights by priority</h3>
                {bandCounts.map((b) => (
                  <button
                    key={b.id}
                    className={`band-row ${bandFilter === b.id ? "on" : ""}`}
                    onClick={() => setBandFilter(bandFilter === b.id ? null : b.id)}
                    disabled={!b.n}
                    aria-pressed={bandFilter === b.id}
                  >
                    <span>{b.label}</span>
                    <span className="hbar-track">
                      <span className="hbar-fill" style={{ width: `${(b.n / bandMax) * 100}%`, background: b.color }} />
                    </span>
                    <span className="tabular">{b.n}</span>
                  </button>
                ))}
              </div>
            </div>
          </section>
        </div>

        <AskBar workspaceId={workspaceId} range={range} account={account} />

        <div className="grid-12">
          <div className="span-6">
            <section className="card">
              <div className="card-head">
                <h2>{data.judged_against === "target" ? "Below target" : "Below average"}</h2>
                <span className="xsmall muted">
                  {data.campaigns.wasting.length} of {data.campaigns.count} campaigns
                </span>
              </div>
              <div className="card-body">
                {data.campaigns.wasting.length ? (
                  <CampaignTable rows={data.campaigns.wasting} kind="wasting" cur={cur} valueTracking={h.value_tracking} hrefOf={campaignHref} />
                ) : (
                  <p className="small muted">{h.threshold_note ?? "No campaign is clearly below in this period."}</p>
                )}
                {data.campaigns.history.length > 0 && (
                  <p className="xsmall muted" style={{ marginTop: 10 }}>
                    Plus {data.campaigns.history.length} paused or removed campaign{data.campaigns.history.length === 1 ? "" : "s"} with spend, shown as history only.
                  </p>
                )}
              </div>
            </section>
          </div>
          <div className="span-6">
            <section className="card">
              <div className="card-head">
                <h2>{data.judged_against === "target" ? "Meeting your target" : "Best performers"}</h2>
                <span className="xsmall muted">{data.judged_against === "target" ? "Against your target" : "vs account average"}</span>
              </div>
              <div className="card-body">
                {data.campaigns.top.length ? (
                  <CampaignTable rows={data.campaigns.top} kind="top" cur={cur} valueTracking={h.value_tracking} hrefOf={campaignHref} />
                ) : (
                  <p className="small muted">
                    {data.judged_against === "target" ? "No campaign meets the target on a real share of spend." : "No campaign beats the account average by 20% or more on a real share of spend."}
                  </p>
                )}
              </div>
            </section>
          </div>
        </div>

        {!data.limited && (
        <section className="card" id="questions">
          <div className="card-head">
            <div>
              <h2>Business questions</h2>
              <div className="xsmall muted">Most important first. Answers use your connected ad platforms, store and website data.</div>
            </div>
            <div className="filter-pills">
              {(
                [
                  ["answered", `Answered ${answered}`],
                  ["unavailable", `Needs data ${needsData}`],
                  ["all", `All ${data.questions.length}`],
                ] as [QFilter, string][]
              ).map(([v, l]) => (
                <button key={v} aria-pressed={qf === v} onClick={() => setQf(v)}>
                  {l}
                </button>
              ))}
            </div>
          </div>
          <div className="card-body">
            <div className="qa-list">
              {(allQs ? questions : questions.slice(0, QUESTIONS_SHOWN)).map((q) => (
                <QuestionItem key={q.id} q={q} sources={data.sources} open={openQs.has(q.id)} onToggle={() => toggleQ(q.id)} />
              ))}
            </div>
            {questions.length > QUESTIONS_SHOWN && (
              <button className="btn-link small" style={{ marginTop: 12 }} onClick={() => setAllQs(!allQs)}>
                {allQs ? "Show fewer" : `Show all ${questions.length} questions`}
              </button>
            )}
          </div>
        </section>
        )}

        <div className="grid-12">
          <div className="span-5">
            <section className="card">
              <div className="card-head">
                <h2>Connected data</h2>
              </div>
              <div className="card-body">
                <ul className="health-list">
                  {data.sources.map((s) => (
                    <li key={s.id} title={s.connected ? "Connected" : s.hint}>
                      {s.connected ? <IconCheckCircle size={16} style={{ color: "var(--c-growth)" }} /> : <span className="ring-dot" />}
                      <span className="grow">{s.name}</span>
                      {s.connected ? <Chip tone="good">Connected</Chip> : <span className="xsmall muted">Not connected</span>}
                    </li>
                  ))}
                </ul>
                <p className="xsmall muted" style={{ marginTop: 10 }}>
                  Questions that need a source that isn&apos;t connected stay unavailable, never zero. See <Link href={workspaceHref(workspaceId, "data")}>Integrations</Link>.
                </p>
              </div>
            </section>
          </div>
          <div className="span-7">
            <section className="card">
              <div className="card-head">
                <h2>
                  <IconInfo size={18} style={{ color: "var(--muted)" }} /> How insights are worked out
                </h2>
              </div>
              <div className="card-body">
                <ul className="rules">
                  {data.rules.map((r, i) => (
                    <li key={i} className="small ink-2">
                      {r}
                    </li>
                  ))}
                </ul>
              </div>
            </section>
          </div>
        </div>
      </div>
    </>
  );
}
