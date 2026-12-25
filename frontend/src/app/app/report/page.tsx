"use client";

/*
 * Monthly client report (/app/report/?id=<workspace>&month=2026-11): one branded sheet an
 * agency saves as PDF and sends to its client.
 *
 * The sheet itself is always light, uses the agency's name, logo and colour, and never
 * names getmatics. The toolbar, the editor and the "Before you send" list stay on screen
 * and are not printed. PDF comes from the browser's own print dialog. The sheet is a
 * one-column table when printed, because browsers repeat a table's head and foot on every
 * page: that gives each page its margins while @page has none, which keeps the browser's
 * own header and footer (date, address) off the client's copy.
 */

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ReactNode, Suspense, useEffect, useState } from "react";
import { api, ClientReport, Figure } from "@/lib/api";
import { fmtDay, fmtRange, money, moneyAxis, countAxis, num, pct, symbolFor, times } from "@/lib/format";
import { defaultMonth, markColor, monthName, monthOption, reportMonths, textLines } from "@/lib/report";
import { handleError } from "@/lib/session";
import { FullPageLoading, workspaceHref } from "@/components/AppShell";
import { niceTicks } from "@/components/charts";
import { IconAlert, IconDownload, IconInfo } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Note } from "@/components/ui";

type Good = "up" | "down" | "none";

/** "▲ 12%" against the earlier month; coloured only where up or down is clearly good. */
function Move({ f, good = "up" }: { f?: Figure; good?: Good }) {
  if (!f || f.change_pct === null) return null;
  const p = f.change_pct;
  const flat = Math.abs(p) < 0.5;
  const tone = flat || good === "none" ? "" : p > 0 === (good === "up") ? "good" : "bad";
  return (
    <span className={`rp-move ${tone}`}>
      {flat ? "No change" : `${p > 0 ? "▲" : "▼"} ${num(Math.round(Math.abs(p)))}%`}
    </span>
  );
}

/** Conversions can be fractions: one decimal while small, none from 100. */
const conv = (v: number | null | undefined) => num(v, (v ?? 0) >= 100 ? 0 : 1);

/** ``was``: the earlier value itself, for rates and positions where "% change" confuses. */
function Kpi({ label, value, f, good, was }: { label: string; value: string; f?: Figure; good?: Good; was?: (v: number) => string }) {
  return (
    <div className="rp-kpi">
      <span>{label}</span>
      <strong>{value}</strong>
      {!was ? <Move f={f} good={good} /> : f?.previous != null && <span className="rp-move">was {was(f.previous)}</span>}
    </div>
  );
}

function Section({ title, sub, children }: { title: string; sub?: string; children: ReactNode }) {
  return (
    <section className="rp-section">
      <h2>{title}</h2>
      {sub && <p className="rp-sub">{sub}</p>}
      {children}
    </section>
  );
}

/** One measure per day as columns. A single series, so the title names it. */
function DayColumns({ title, days, axis, exact }: { title: string; days: { date: string; value: number }[]; axis: (v: number) => string; exact: (v: number) => string }) {
  const W = 700;
  const H = 130;
  const left = 48;
  const ticks = niceTicks(Math.max(0, ...days.map((d) => d.value)), 3);
  const top = ticks[ticks.length - 1];
  const step = (W - left) / days.length;
  const bar = Math.min(16, step - 3);
  const y = (v: number) => 8 + (H - 30) * (1 - Math.max(0, v) / top);
  const every = days.length > 16 ? 7 : days.length > 8 ? 2 : 1;
  return (
    <figure className="rp-chart">
      <figcaption>{title}</figcaption>
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={title}>
        {ticks.map((t) => (
          <g key={t}>
            <line x1={left} x2={W} y1={y(t)} y2={y(t)} className="rp-grid" />
            <text x={left - 8} y={y(t) + 3.5} textAnchor="end">
              {axis(t)}
            </text>
          </g>
        ))}
        {days.map((d, i) => {
          const x = left + i * step + (step - bar) / 2;
          const h = y(0) - y(d.value);
          const r = Math.min(3, h, bar / 2);
          return (
            <g key={d.date}>
              {h > 0 && <path className="rp-bar" d={`M${x},${y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${bar - 2 * r}q${r},0 ${r},${r}v${h - r}z`} />}
              <rect x={left + i * step} y={0} width={step} height={H - 22} fill="transparent">
                <title>{`${fmtDay(d.date, true)}: ${exact(d.value)}`}</title>
              </rect>
              {i % every === 0 && (
                <text x={x + bar / 2} y={H - 6} textAnchor="middle">
                  {Number(d.date.slice(8))}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </figure>
  );
}

/** Every day of the period, so a day without ads or orders keeps its place on the axis. */
function everyDay<T extends { date: string }>(r: ClientReport, rows: T[], pick: (row: T) => number): { date: string; value: number }[] {
  const by = new Map(rows.map((d) => [d.date, pick(d)]));
  const last = Number(r.period.end.slice(8));
  return Array.from({ length: last }, (_, i) => {
    const date = `${r.month}-${String(i + 1).padStart(2, "0")}`;
    return { date, value: by.get(date) ?? 0 };
  });
}

function Kpis({ r }: { r: ClientReport }) {
  const store = r.sales.length === 1 ? r.sales[0] : null;
  const t = r.ads?.totals;
  const cur = r.ads?.currency ?? null;
  const site = r.website?.analytics.length === 1 ? r.website.analytics[0] : null;
  const items: ReactNode[] = [];
  if (store) {
    const f = store.figures;
    items.push(<Kpi key="net" label="Net sales" value={money(f.net_sales.value, store.currency)} f={f.net_sales} />);
    items.push(<Kpi key="orders" label="Orders" value={num(f.orders.value)} f={f.orders} />);
  }
  if (t?.cost) items.push(<Kpi key="cost" label="Ad spend" value={money(t.cost.value, cur)} f={t.cost} good="none" />);
  if (store?.figures.total_roas.value != null) {
    items.push(<Kpi key="mer" label={`Sales per ${symbolFor(store.currency)}1 of ads`} value={money(store.figures.total_roas.value, store.currency)} f={store.figures.total_roas} />);
  }
  if (!store && t?.conversions) {
    items.push(<Kpi key="conv" label="Conversions" value={conv(t.conversions.value)} f={t.conversions} />);
    if (t.cost_per_conversion?.value != null) items.push(<Kpi key="cpa" label="Cost per conversion" value={money(t.cost_per_conversion.value, cur)} f={t.cost_per_conversion} good="down" />);
    if (t.conversions_value?.value) items.push(<Kpi key="roas" label="ROAS" value={times(t.roas?.value)} f={t.roas} />);
  } else if (!store && t) {
    items.push(<Kpi key="clicks" label="Ad clicks" value={num(t.clicks?.value)} f={t.clicks} />);
    items.push(<Kpi key="cpc" label="Cost per click" value={money(t.avg_cpc?.value, cur)} f={t.avg_cpc} good="down" />);
  }
  if (site && items.length < 4) items.push(<Kpi key="visits" label="Website visits" value={num(site.figures.sessions.value)} f={site.figures.sessions} />);
  return items.length ? <div className="rp-kpis">{items.slice(0, 4)}</div> : null;
}

function Store({ r }: { r: ClientReport }) {
  return r.sales.map((s) => {
    const f = s.figures;
    const m = (v: number | null) => money(v, s.currency);
    return (
      <Section key={s.currency} title={r.sales.length > 1 ? `Store sales (${s.currency})` : "Store sales"}>
        <DayColumns title="Net sales by day" days={everyDay(r, s.daily, (d) => d.net_sales)} axis={(v) => moneyAxis(v, s.currency)} exact={m} />
        <div className="rp-facts">
          <Kpi label="Average order" value={m(f.average_order_value.value)} f={f.average_order_value} />
          <Kpi label="New customers" value={num(f.new_customers.value)} f={f.new_customers} />
          <Kpi label="Returning customers" value={num(f.returning_customers.value)} f={f.returning_customers} />
          <Kpi label="Refunds" value={m(f.refunds.value)} f={f.refunds} good="down" />
        </div>
        {s.products.length > 0 && (
          <table className="rp-table">
            <thead>
              <tr>
                <th>Best-selling products</th>
                <th>Units</th>
                <th>Sales</th>
              </tr>
            </thead>
            <tbody>
              {s.products.map((p) => (
                <tr key={p.name}>
                  <td>{p.name}</td>
                  <td>{num(p.units)}</td>
                  <td>{m(p.net_sales)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Section>
    );
  });
}

function Ads({ r }: { r: ClientReport }) {
  const ads = r.ads;
  if (!ads) return null;
  const values = ads.platforms.some((p) => p.figures.conversions_value.value);
  const several = new Set(ads.campaigns.map((c) => c.platform)).size > 1;
  return (
    <Section title="Advertising">
      {ads.daily && <DayColumns title="Ad spend by day" days={everyDay(r, ads.daily, (d) => d.cost)} axis={(v) => moneyAxis(v, ads.currency)} exact={(v) => money(v, ads.currency)} />}
      {ads.daily && ads.platforms.length === 1 && ads.daily.some((d) => d.conversions) && (
        <DayColumns title="Conversions by day" days={everyDay(r, ads.daily, (d) => d.conversions ?? 0)} axis={countAxis} exact={(v) => conv(v)} />
      )}
      <table className="rp-table">
        <thead>
          <tr>
            <th>Platform</th>
            <th>Spend</th>
            <th>Clicks</th>
            <th>Conversions</th>
            <th>Cost per conv.</th>
            {values && <th>ROAS</th>}
          </tr>
        </thead>
        <tbody>
          {ads.platforms.map((p) => {
            const f = p.figures;
            return (
              <tr key={p.name}>
                <td>{p.name}</td>
                <td>
                  {money(f.cost.value, p.currency)} <Move f={f.cost} good="none" />
                </td>
                <td>
                  {num(f.clicks.value)} <Move f={f.clicks} />
                </td>
                <td>
                  {conv(f.conversions.value)} <Move f={f.conversions} />
                </td>
                <td>
                  {money(f.cost_per_conversion.value, p.currency)} <Move f={f.cost_per_conversion} good="down" />
                </td>
                {values && (
                  <td>
                    {f.conversions_value.value ? times(f.roas.value) : "—"} {f.conversions_value.value ? <Move f={f.roas} /> : null}
                  </td>
                )}
              </tr>
            );
          })}
        </tbody>
      </table>
      {ads.campaigns.length > 0 && (
        <table className="rp-table">
          <thead>
            <tr>
              <th>{ads.campaign_count > ads.campaigns.length ? `Campaigns with the most spend (${ads.campaigns.length} of ${ads.campaign_count})` : "Campaigns"}</th>
              <th>Spend</th>
              <th>Conversions</th>
              <th>Cost per conv.</th>
              {values && <th>ROAS</th>}
            </tr>
          </thead>
          <tbody>
            {ads.campaigns.map((c, i) => (
              <tr key={i}>
                <td>
                  {c.name}
                  {several && <small>{c.platform}</small>}
                </td>
                <td>{money(c.cost, c.currency)}</td>
                <td>{conv(c.conversions)}</td>
                <td>{money(c.cost_per_conversion, c.currency)}</td>
                {values && <td>{c.conversions_value ? times(c.roas) : "—"}</td>}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Section>
  );
}

function Website({ r }: { r: ClientReport }) {
  if (!r.website) return null;
  return (
    <Section title="Website">
      {r.website.analytics.map((g) => {
        const f = g.figures;
        return (
          <div key={g.name} className="rp-block">
            <div className="rp-facts">
              <Kpi label="Visits" value={num(f.sessions.value)} f={f.sessions} />
              <Kpi label="New visitors" value={num(f.new_users.value)} f={f.new_users} />
              <Kpi label="Engaged visits" value={pct(f.engagement_rate.value, 0)} f={f.engagement_rate} was={(v) => pct(v, 0)} />
            </div>
            <table className="rp-table">
              <thead>
                <tr>
                  <th>Where visits came from</th>
                  <th>Visits</th>
                  <th>Share</th>
                </tr>
              </thead>
              <tbody>
                {g.channels.map((c) => (
                  <tr key={c.name}>
                    <td>{c.name}</td>
                    <td>{num(c.sessions)}</td>
                    <td>{pct(f.sessions.value ? c.sessions / f.sessions.value : null, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })}
      {r.website.search.map((g) => {
        const f = g.figures;
        return (
          <div key={g.name} className="rp-block">
            <h3>Unpaid Google Search</h3>
            <div className="rp-facts">
              <Kpi label="Clicks" value={num(f.clicks.value)} f={f.clicks} />
              <Kpi label="Times shown" value={num(f.impressions.value)} f={f.impressions} />
              <Kpi label="Average position" value={f.position.value === null ? "—" : f.position.value.toFixed(1)} f={f.position} was={(v) => v.toFixed(1)} />
            </div>
            {g.queries.length > 0 && (
              <table className="rp-table">
                <thead>
                  <tr>
                    <th>Top searches</th>
                    <th>Clicks</th>
                    <th>Position</th>
                  </tr>
                </thead>
                <tbody>
                  {g.queries.map((q) => (
                    <tr key={q.name}>
                      <td>{q.name}</td>
                      <td>{num(q.clicks)}</td>
                      <td>{q.position === null ? "—" : q.position.toFixed(1)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        );
      })}
    </Section>
  );
}

function definitions(r: ClientReport): string[] {
  const out: string[] = [];
  const before = monthName(r.previous_period.start.slice(0, 7), false);
  out.push(
    r.complete
      ? `Changes compare ${monthName(r.month, false)} with ${before}.`
      : `Figures run to ${fmtDay(r.period.end, true)}. Changes compare them with the same days of ${before}.`,
  );
  if (r.sales.length) out.push("Net sales are product sales after discounts and refunds, without shipping and tax, from Shopify.");
  if (r.sales.length && r.ads) out.push("Sales per 1 of ads is all net sales divided by ad spend, whatever brought the order.");
  if (r.ads) {
    out.push("Conversions and ROAS are reported by each ad platform and are not the same as store orders. ROAS is conversion value divided by ad spend.");
    if (r.ads.platforms.length > 1) out.push("Each platform counts conversions its own way and two platforms can count the same order, so they are not added together.");
  }
  if (r.website?.analytics.length) out.push("Website visits are sessions in Google Analytics.");
  if (r.website?.search.length) out.push("Search figures come from Google Search Console.");
  return out;
}

function Sheet({ r, summary, nextSteps }: { r: ClientReport; summary: string; nextSteps: string }) {
  const b = r.branding;
  const name = b.name ?? b.default_name ?? "";
  const color = markColor(b.color);
  const lines = textLines(summary);
  const next = textLines(nextSteps);
  const list = (items: string[]) => (
    <ul className="rp-list">
      {items.map((l, i) => (
        <li key={i}>{l}</li>
      ))}
    </ul>
  );
  return (
    <table className="rp-sheet" style={{ ["--rp-brand" as string]: color }} role="presentation">
      <thead aria-hidden="true">
        <tr>
          <td />
        </tr>
      </thead>
      <tfoot aria-hidden="true">
        <tr>
          <td />
        </tr>
      </tfoot>
      <tbody>
        <tr>
          <td className="rp-body">
            <header className="rp-head">
              {b.logo ? <img src={b.logo} alt={name} /> : <strong className="rp-name">{name}</strong>}
              <span>Monthly report</span>
            </header>
            <h1>{r.workspace.name}</h1>
            <p className="rp-period">
              {monthName(r.month)}
              {!r.complete && ` · ${fmtRange(r.period.start, r.period.end)}`}
            </p>
            {lines.length > 0 && <Section title="Summary">{list(lines)}</Section>}
            <Kpis r={r} />
            <Store r={r} />
            <Ads r={r} />
            <Website r={r} />
            {!r.sales.length && !r.ads && !r.website && <p className="rp-empty">There are no figures for {monthName(r.month)}.</p>}
            {next.length > 0 && <Section title="Next steps">{list(next)}</Section>}
            <footer className="rp-foot">
              <p>
                <strong>Prepared by {name}</strong>
                {b.contact && <> · {b.contact}</>}
              </p>
              <p>{definitions(r).join(" ")}</p>
            </footer>
          </td>
        </tr>
      </tbody>
    </table>
  );
}

function ReportPage() {
  const params = useSearchParams();
  const id = params.get("id");
  const asked = params.get("month");
  const months = reportMonths();
  const [month, setMonth] = useState(asked && /^\d{4}-\d{2}$/.test(asked) ? asked : defaultMonth());
  const [r, setR] = useState<ClientReport | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);
  const [editing, setEditing] = useState(false);
  // The editor starts from the automatic summary, so people correct it instead of starting blank.
  const [summary, setSummary] = useState("");
  const [nextSteps, setNextSteps] = useState("");
  const [saved, setSaved] = useState({ summary: "", nextSteps: "" });
  const [busy, setBusy] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const dirty = summary !== saved.summary || nextSteps !== saved.nextSteps;

  useEffect(() => {
    if (!id) return;
    let current = true;
    setError(null);
    setR(null);
    api
      .clientReport(id, month)
      .then((x) => {
        if (!current) return;
        const text = { summary: x.notes.summary ?? x.highlights.join("\n"), nextSteps: x.notes.next_steps ?? "" };
        setR(x);
        setSaved(text);
        setSummary(text.summary);
        setNextSteps(text.nextSteps);
        setSaveError(null);
      })
      .catch((err) => current && setError(handleError(err, "Could not load the report.")));
    return () => {
      current = false;
    };
  }, [id, month, retry]);

  // The browser offers the page title as the PDF's file name.
  useEffect(() => {
    if (!r) return;
    const before = document.title;
    document.title = `${r.workspace.name} - ${monthName(r.month)} report`;
    return () => {
      document.title = before;
    };
  }, [r]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (e: BeforeUnloadEvent) => e.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (!id) return <ErrorState title="No client selected" message="Open a report from a workspace's Reports page." />;

  const auto = r?.highlights.join("\n") ?? "";
  const save = async (): Promise<boolean> => {
    if (!r || !dirty) return true;
    setBusy(true);
    setSaveError(null);
    try {
      // The untouched automatic text is not stored, so it keeps following the figures.
      await api.saveReportNotes(id, { month: r.month, summary: summary.trim() === auto.trim() ? null : summary, next_steps: nextSteps });
      const text = { summary: summary.trim() ? summary : auto, nextSteps };
      setSummary(text.summary);
      setSaved(text);
      return true;
    } catch (err) {
      setSaveError(handleError(err) ?? "Could not save your text.");
      return false;
    } finally {
      setBusy(false);
    }
  };
  const changeMonth = (m: string) => {
    if (dirty && !window.confirm("Leave without saving your text?")) return;
    setMonth(m);
    const url = new URL(window.location.href);
    url.searchParams.set("month", m);
    window.history.replaceState(null, "", url.toString());
  };

  const brandHref = workspaceHref(id, "settings", "&section=organization");
  return (
    <div className="rp-page">
      <div className="rp-bar-top rp-screen">
        <Link className="btn btn-ghost btn-sm" href={workspaceHref(id, "reports")}>
          ← Reports
        </Link>
        <span className="row wrap" style={{ gap: 8 }}>
          <select className="select" aria-label="Month" value={month} onChange={(e) => changeMonth(e.target.value)}>
            {!months.includes(month) && <option value={month}>{monthName(month)}</option>}
            {months.map((m) => (
              <option key={m} value={m}>
                {monthOption(m)}
              </option>
            ))}
          </select>
          {r?.can_edit && (
            <button className="btn btn-secondary" aria-expanded={editing} onClick={() => setEditing(!editing)}>
              {editing ? "Close editor" : "Edit text"}
            </button>
          )}
          <button
            className="btn btn-primary"
            disabled={!r || busy}
            onClick={async () => {
              if (await save()) window.print();
            }}
          >
            <IconDownload /> Save as PDF
          </button>
        </span>
      </div>

      {error ? (
        <div className="rp-screen">
          <ErrorState title="Could not load the report" message={error} onRetry={() => setRetry((n) => n + 1)} />
        </div>
      ) : !r ? (
        <FullPageLoading />
      ) : (
        <>
          <div className="rp-side rp-screen">
            {saveError && (
              <Note tone="bad" icon={<IconAlert />} title="Your text was not saved">
                {saveError}
              </Note>
            )}
            {!r.branding.is_set && (
              <Note
                icon={<IconInfo />}
                title="Add your logo and color"
                action={
                  r.can_brand ? (
                    <Link className="btn btn-secondary btn-sm" href={brandHref}>
                      Set up branding
                    </Link>
                  ) : undefined
                }
              >
                {r.can_brand ? "They appear on every client's report." : "An owner or admin can set them in Settings > Organization."}
              </Note>
            )}
            {editing && (
              <section className="card card-pad stack" style={{ gap: 14 }}>
                <div className="field">
                  <div className="spread">
                    <label htmlFor="rp-summary">Summary</label>
                    {summary.trim() !== auto.trim() && auto && (
                      <button className="btn btn-ghost btn-sm" onClick={() => setSummary(auto)}>
                        Use the automatic summary
                      </button>
                    )}
                  </div>
                  <textarea id="rp-summary" className="input rp-text" rows={6} maxLength={4000} value={summary} onChange={(e) => setSummary(e.target.value)} />
                </div>
                <div className="field">
                  <label htmlFor="rp-next">Next steps</label>
                  <textarea id="rp-next" className="input rp-text" rows={4} maxLength={4000} value={nextSteps} placeholder="What you plan to do for this client next month" onChange={(e) => setNextSteps(e.target.value)} />
                  <span className="hint">Each line becomes a bullet point. Leave this empty to leave the section out.</span>
                </div>
                <div className="row" style={{ gap: 10 }}>
                  <button className="btn btn-primary btn-sm" disabled={!dirty || busy} onClick={() => void save()}>
                    {busy ? "Saving…" : dirty ? "Save text" : "Saved"}
                  </button>
                </div>
              </section>
            )}
            {r.checks.length > 0 && (
              <Note tone="warn" icon={<IconAlert />} title="Before you send">
                <ul className="rp-checks">
                  {r.checks.map((c) => (
                    <li key={c}>{c}</li>
                  ))}
                </ul>
                Only you see this. It is not part of the PDF.
              </Note>
            )}
          </div>
          <Sheet r={r} summary={summary} nextSteps={nextSteps} />
        </>
      )}
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <ReportPage />
    </Suspense>
  );
}
