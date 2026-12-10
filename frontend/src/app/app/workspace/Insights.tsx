"use client";

/*
 * Insights: "Where is my money working, where is it wasted, and what do I do next?"
 * Everything here comes from GET /metrics/insights, the same rule-based engine the
 * ChatGPT tools use, so the two never disagree. Order on the page = urgency.
 */

import Link from "next/link";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { api, Basis, Confidence, InsightCampaign, InsightQuestion, InsightRecord, Insights, Severity } from "@/lib/api";
import { addDays, fmtDay, iso, parseDay, titleCase } from "@/lib/format";
import { METRICS } from "@/lib/metrics";
import { handleError } from "@/lib/session";
import { IconAlert, IconArrowRight, IconCalendar, IconCheckCircle, IconChevronDown, IconInfo, IconLock } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { Chip, Note, Segmented, Skeleton, Tone } from "@/components/ui";
import { workspaceHref } from "@/components/AppShell";
import { TargetsCard } from "./Targets";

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

export function useInsights(workspaceId: string, range: Range, account: string, reload = 0) {
  const [data, setData] = useState<Insights | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef("");
  const key = `${range.start}|${range.end}|${account}|${reload}`;
  useEffect(() => {
    latest.current = key;
    setLoading(true);
    api
      .metrics<Insights>(workspaceId, "insights", { start: range.start, end: range.end, account: account || undefined })
      .then((d) => {
        if (latest.current !== key) return;
        setData(d);
        setError(null);
      })
      .catch((err) => latest.current === key && setError(handleError(err, "Could not load insights.")))
      .finally(() => latest.current === key && setLoading(false));
  }, [workspaceId, key, range.start, range.end, account]);
  return { data, loading, error };
}

function SevChip({ s, short = false }: { s: Severity; short?: boolean }) {
  if (s === "none") return null;
  return (
    <Chip tone={SEVERITY_TONE[s]} dot={s === "critical"}>
      {short && s === "critical" ? "Critical" : SEVERITY_LABEL[s]}
    </Chip>
  );
}

const CONFIDENCE_LABEL: Record<Confidence, string> = { high: "High confidence", medium: "Medium confidence", low: "Low confidence" };
const BASIS_LABEL: Record<Basis, string> = {
  target: "vs your target",
  account_average: "vs account average",
  previous_period: "vs previous period",
  threshold: "fixed threshold",
  observed: "observed",
};

/** Confidence, basis, impact, evidence and limits of one insight. */
function Evidence({ r }: { r: InsightRecord }) {
  const [open, setOpen] = useState(false);
  const more = r.evidence.length > 0 || r.limitations.length > 0;
  return (
    <div className="evidence">
      <div className="row wrap" style={{ gap: 6 }}>
        <Chip tone={r.confidence === "low" ? "warn" : "neutral"} title="How much data supports this">
          {CONFIDENCE_LABEL[r.confidence]}
        </Chip>
        <Chip tone="neutral" title={r.target ? `${r.target.label}: ${r.target.value}` : undefined}>
          {BASIS_LABEL[r.basis]}
        </Chip>
        {more && (
          <button type="button" className="btn-link xsmall" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide" : "Evidence and limits"}
            <IconChevronDown size={12} style={{ transform: open ? "rotate(180deg)" : undefined }} />
          </button>
        )}
      </div>
      {r.impact?.text && <div className="xsmall ink-2">{r.impact.text}</div>}
      {open && (
        <div className="xsmall muted stack" style={{ gap: 4, marginTop: 4 }}>
          {r.evidence.length > 0 && (
            <ul className="rec-items">
              {r.evidence.map((e, i) => (
                <li key={i}>
                  <span className="truncate">
                    {e.label}
                    {e.status && e.status !== "ENABLED" ? ` (${titleCase(e.status)})` : ""}
                  </span>
                  <span className="tabular">{e.value}</span>
                </li>
              ))}
            </ul>
          )}
          {r.limitations.map((l, i) => (
            <div key={i}>• {l}</div>
          ))}
          <div>
            Source: {r.source}. Period {fmtDay(r.period.start, true)} – {fmtDay(r.period.end, true)}.
          </div>
        </div>
      )}
    </div>
  );
}

function Section({ title, extra, children, id }: { title: ReactNode; extra?: ReactNode; children: ReactNode; id?: string }) {
  return (
    <section className="card" id={id}>
      <div className="card-head">
        <h2>{title}</h2>
        {extra}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}

/** Change against the previous period, coloured by whether up is good. */
export function Pct({ p, direction }: { p: number | null | undefined; direction: "up" | "down" | "neutral" }) {
  if (p === null || p === undefined) return <span className="delta neutral">no earlier data</span>;
  const flat = Math.abs(p) < 0.05;
  const tone = flat || direction === "neutral" ? "neutral" : (direction === "up") === p > 0 ? "good" : "bad";
  return (
    <span className={`delta ${tone}`}>
      {flat ? "→" : p > 0 ? "▲" : "▼"} {Math.abs(p).toLocaleString(undefined, { maximumFractionDigits: 1 })}%<span className="base">vs prev.</span>
    </span>
  );
}

function money(v: number | null | undefined, cur: string | null) {
  return METRICS.cost.fmt(v ?? null, cur);
}

function effOf(c: { roas: number | null; cost_per_conversion: number | null }, valueTracking: boolean, cur: string | null) {
  return valueTracking ? METRICS.roas.fmt(c.roas, cur) : METRICS.cost_per_conversion.fmt(c.cost_per_conversion, cur);
}

function CampaignTable({ rows, kind, cur, valueTracking }: { rows: InsightCampaign[]; kind: "top" | "wasting"; cur: string | null; valueTracking: boolean }) {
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
                  <span className="truncate">{c.campaign}</span>
                  {!c.active && <Chip tone="neutral">{titleCase(c.status)}</Chip>}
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
                <td className="num" style={{ color: "var(--down)", fontWeight: 500 }}>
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

function RecommendationCard({ r, n, cur }: { r: InsightRecord; n: number; cur: string | null }) {
  const [open, setOpen] = useState(r.severity === "critical" && r.items.length > 0);
  return (
    <div className={`rec sev-${r.severity}`}>
      <span className="rec-n">{n}</span>
      <div className="grow stack" style={{ gap: 6 }}>
        <div className="spread" style={{ alignItems: "flex-start" }}>
          <div className="row wrap" style={{ gap: 8 }}>
            <strong>{r.title}</strong>
            <SevChip s={r.severity} />
          </div>
          {r.impact && r.impact.amount !== null && (
            <span className="rec-impact" title={r.impact.text}>
              {r.impact.kind === "estimated_excess" ? "≈ " : ""}
              {money(r.impact.amount, cur)}
              <span className="xsmall muted"> {r.impact.kind === "observed_spend" ? "spent, no conv." : "est. above target"}</span>
            </span>
          )}
        </div>
        <div className="small ink-2">{r.why}</div>
        <div className="small">
          <span className="muted">What to review: </span>
          {r.action}
        </div>
        <Evidence r={r} />
        {r.items.length > 0 && (
          <div>
            <button className="btn-link small" onClick={() => setOpen(!open)} aria-expanded={open}>
              {open ? "Hide" : "Show"} {r.items.length} item{r.items.length === 1 ? "" : "s"}
              <IconChevronDown size={14} style={{ transform: open ? "rotate(180deg)" : undefined }} />
            </button>
            {open && (
              <ul className="rec-items">
                {r.items.map((it, i) => (
                  <li key={i}>
                    <span className="truncate">{it.label}</span>
                    <span className="xsmall muted tabular">{it.detail}</span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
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
          ) : (
            <>
              {q.status === "partial" && (
                <span className="hide-sm">
                  <Chip tone="neutral" title={q.note ?? undefined}>
                    Google Ads only
                  </Chip>
                </span>
              )}
              <SevChip s={q.priority === "info" ? "none" : q.priority} />
            </>
          )}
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

type QFilter = "all" | "answered" | "unavailable";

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
  const [reload, setReload] = useState(0);
  const { data, loading, error } = useInsights(workspaceId, range, account, reload);
  const [qf, setQf] = useState<QFilter>("answered");
  const [openQs, setOpenQs] = useState<Set<string>>(new Set());
  const toggleQ = (id: string) =>
    setOpenQs((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const questions = useMemo(() => {
    const qs = data?.questions ?? [];
    return qf === "all" ? qs : qf === "answered" ? qs.filter((q) => q.status !== "unavailable") : qs.filter((q) => q.status === "unavailable");
  }, [data, qf]);

  if (!data && error) {
    return (
      <>
        {head}
        <Note tone="bad" icon={<IconAlert />} title="Could not load insights">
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
          <div className="card" style={{ padding: 22 }}>
            <Skeleton h={22} w="60%" />
            <div style={{ height: 14 }} />
            <Skeleton h={60} />
          </div>
          <div className="card" style={{ padding: 22 }}>
            <Skeleton h={180} />
          </div>
        </div>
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
            {data.last_activity && (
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
  const urgent = data.alerts.filter((a) => a.severity === "critical" || a.severity === "warning");
  const other = data.alerts.filter((a) => a.severity !== "critical" && a.severity !== "warning");
  const answerable = data.questions.filter((q) => q.status !== "unavailable").length;
  const ch = h.changes;

  return (
    <>
      {head}
      <div className={`stack ${loading ? "stale" : ""}`}>
        {(importing || data.data_quality.status === "pending") && (
          <Note tone="busy" icon={<IconInfo />} title="History is still importing">
            Insights for older days may change until it finishes.
          </Note>
        )}

        <section className="card insight-hero">
          <div className="insight-summary">
            <div className="xsmall muted">
              {fmtDay(data.period.start, true)} – {fmtDay(data.period.end, true)}
            </div>
            <p>{h.summary}</p>
            <div className="row wrap" style={{ gap: 10 }}>
              {data.judged_against === "target" && data.target_used ? (
                <Chip tone="good">
                  Judged against your target: {data.target_used.name === "target_roas" ? METRICS.roas.fmt(data.target_used.value, cur) : money(data.target_used.value, cur)}
                  {data.target_used.name === "target_roas" ? " ROAS" : " per conversion"}
                </Chip>
              ) : (
                <a className="small" href="#targets">
                  <Chip tone="neutral">Judged against the account average · Set targets</Chip>
                </a>
              )}
              {urgent.length === 0 ? (
                <Chip tone="good" dot>
                  Nothing urgent
                </Chip>
              ) : (
                <Chip tone={urgent.some((x) => x.severity === "critical") ? "bad" : "warn"} dot>
                  {urgent.length} need{urgent.length === 1 ? "s" : ""} attention
                </Chip>
              )}
              <a className="small" href="#questions">
                {answerable} of {data.questions.length} questions answered →
              </a>
            </div>
          </div>
          <div className="insight-stats">
            <div>
              <span className="xsmall muted">Spend</span>
              <strong>{money(h.cost, cur)}</strong>
              <Pct p={ch.cost} direction="neutral" />
            </div>
            <div>
              <span className="xsmall muted">{h.value_tracking ? "Conv. value" : "Conversions"}</span>
              <strong>{h.value_tracking ? money(h.conversions_value, cur) : METRICS.conversions.short(h.conversions, cur)}</strong>
              <Pct p={h.value_tracking ? ch.conversions_value : ch.conversions} direction="up" />
            </div>
            <div>
              <span className="xsmall muted">{h.value_tracking ? "ROAS" : "Cost / conv."}</span>
              <strong>{effOf(h, h.value_tracking, cur)}</strong>
              <Pct p={h.value_tracking ? ch.roas : ch.cost_per_conversion} direction={h.value_tracking ? "up" : "down"} />
            </div>
            <div className={h.spend_without_conversions > 0 ? "waste" : ""} title="Spend in this period on flagged campaigns that recorded no conversions. Past spend, not a guaranteed saving.">
              <span className="xsmall muted">Spend without conv.</span>
              <strong>{money(h.spend_without_conversions, cur)}</strong>
              <span className="xsmall muted">
                {h.spend_without_conversions_share ? `${Math.round(h.spend_without_conversions_share * 100)}% of spend` : "no campaign over thresholds"}
              </span>
            </div>
          </div>
        </section>

        {data.sample && !data.sample.enough && (
          <Note tone="warn" icon={<IconInfo />} title="Too little data for firm conclusions">
            {data.sample.note} Insights below are labelled low confidence; none of them shows a loss.
          </Note>
        )}

        {data.alerts.length > 0 && (
          <Section title={<>Needs your attention <Chip tone={urgent.some((a) => a.severity === "critical") ? "bad" : "warn"}>{urgent.length}</Chip></>}>
            <div className="stack" style={{ gap: 10 }}>
              {urgent.map((a) => (
                <div key={a.id} className={`alert-row sev-${a.severity}`}>
                  <span className={`icon-sq ${SEVERITY_TONE[a.severity]}`}>
                    <IconAlert />
                  </span>
                  <div className="grow">
                    <div className="row wrap" style={{ gap: 8 }}>
                      <strong>{a.title}</strong>
                      <SevChip s={a.severity} />
                    </div>
                    <div className="small ink-2">{a.detail}</div>
                    {a.action && <div className="xsmall muted" style={{ marginTop: 2 }}>{a.action}</div>}
                    <Evidence r={a} />
                  </div>
                </div>
              ))}
              {other.map((a) => (
                <div key={a.id} className={`alert-row sev-${a.severity}`}>
                  <span className={`icon-sq ${a.severity === "opportunity" ? "accent" : ""}`}>
                    <IconCheckCircle />
                  </span>
                  <div className="grow">
                    <div className="row wrap" style={{ gap: 8 }}>
                      <strong>{a.title}</strong>
                      <SevChip s={a.severity} />
                    </div>
                    <div className="small ink-2">{a.detail}</div>
                    {a.action && <div className="xsmall muted" style={{ marginTop: 2 }}>{a.action}</div>}
                    <Evidence r={a} />
                  </div>
                </div>
              ))}
            </div>
          </Section>
        )}

        <div className="grid-12">
          <div className="span-6">
            <Section
              title={data.judged_against === "target" ? "No conversions or below target" : "No conversions or well below average"}
              extra={<span className="xsmall muted">{data.campaigns.wasting.length} of {data.campaigns.count} campaigns</span>}
            >
              {data.campaigns.wasting.length ? (
                <CampaignTable rows={data.campaigns.wasting} kind="wasting" cur={cur} valueTracking={h.value_tracking} />
              ) : (
                <p className="small muted">{h.threshold_note}</p>
              )}
              {data.campaigns.history.length > 0 && (
                <p className="xsmall muted" style={{ marginTop: 10 }}>
                  {data.campaigns.history.length} paused or removed campaign{data.campaigns.history.length === 1 ? "" : "s"} had spend in this period (
                  {data.campaigns.history.map((c) => c.campaign).join(", ")}). They are shown as history and get no recommendations.
                </p>
              )}
            </Section>
          </div>
          <div className="span-6">
            <Section
              title={data.judged_against === "target" ? "Meeting your target" : "Best relative performers"}
              extra={<span className="xsmall muted">{data.judged_against === "target" ? "Against your target" : "Relative to the account average"}</span>}
            >
              {data.campaigns.top.length ? (
                <CampaignTable rows={data.campaigns.top} kind="top" cur={cur} valueTracking={h.value_tracking} />
              ) : (
                <p className="small muted">
                  {data.judged_against === "target"
                    ? "No campaign meets the target on a real share of spend."
                    : "No campaign beats the account average by 20% or more on a real share of spend."}
                </p>
              )}
            </Section>
          </div>
        </div>

        <Section title="What to review" extra={<span className="xsmall muted">Enabled campaigns, most urgent first. Nothing is changed in your account.</span>}>
          {data.recommendations.length ? (
            <div className="stack" style={{ gap: 10 }}>
              {data.recommendations.map((r, i) => (
                <RecommendationCard key={r.id} r={r} n={i + 1} cur={cur} />
              ))}
            </div>
          ) : (
            <p className="small muted">Nothing stands out: performance is within the normal ranges.</p>
          )}
        </Section>

        <Section
          id="questions"
          title="Your questions"
          extra={
            <Segmented<QFilter>
              label="Show questions"
              value={qf}
              onChange={setQf}
              options={[
                { value: "all", label: `All ${data.questions.length}` },
                { value: "answered", label: `Answered ${answerable}` },
                { value: "unavailable", label: `Needs data ${data.questions.length - answerable}` },
              ]}
            />
          }
        >
          <div className="spread" style={{ marginBottom: 10 }}>
            <p className="xsmall muted">Ordered by priority. Click a question for the answer. Locked ones light up when their data is connected.</p>
            <button className="btn-link xsmall" onClick={() => setOpenQs(openQs.size ? new Set() : new Set(questions.map((q) => q.id)))}>
              {openQs.size ? "Collapse all" : "Expand all"}
            </button>
          </div>
          <div className="qa-list">
            {questions.map((q) => (
              <QuestionItem key={q.id} q={q} sources={data.sources} open={openQs.has(q.id)} onToggle={() => toggleQ(q.id)} />
            ))}
          </div>
        </Section>

        <Section id="targets" title="Targets" extra={<span className="xsmall muted">What insights judge against</span>}>
          <TargetsCard workspaceId={workspaceId} currency={cur} onSaved={() => setReload((n) => n + 1)} />
        </Section>

        <div className="grid-12">
          <div className="span-6">
            <Section title="Data sources">
              <div className="row wrap" style={{ gap: 6 }}>
                {data.sources.map((s) => (
                  <Chip key={s.id} tone={s.connected ? "good" : "neutral"} title={s.connected ? "Connected" : s.hint}>
                    {s.connected ? <IconCheckCircle size={12} /> : <IconLock size={12} />} {s.name}
                  </Chip>
                ))}
              </div>
              <p className="xsmall muted" style={{ marginTop: 10 }}>
                Google Ads is connected in <Link href={workspaceHref(workspaceId, "data")}>Data sources</Link>. Shopify, Meta Ads, Google Analytics and Search Console are coming; their questions answer themselves once connected.
              </p>
            </Section>
          </div>
          <div className="span-6">
            <Section title="How insights are worked out">
              <ul className="rules">
                {data.rules.map((r, i) => (
                  <li key={i} className="small ink-2">
                    {r}
                  </li>
                ))}
              </ul>
            </Section>
          </div>
        </div>
      </div>
    </>
  );
}
