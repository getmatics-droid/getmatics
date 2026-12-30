"use client";

/*
 * Website: "How many people visit, where do they come from, and how do we show up in
 * Google Search?"
 *
 * Traffic from Google Analytics 4 (sessions, engagement, new users, key events, GA4
 * ecommerce revenue) and organic search from Search Console (clicks, impressions,
 * CTR, average position, queries, pages). Each GA4 property and each Search Console
 * site is shown on its own: they are different sites, so nothing is added up.
 */

import { ReactNode, useEffect, useState } from "react";
import { api, Change, GaProperty, GscSite, WebsiteSummary } from "@/lib/api";
import { countAxis, fmtDay, money, num, pct } from "@/lib/format";
import { handleError } from "@/lib/session";
import { ChartCard, countChange, Donut, HBars, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";
import { IconBars, IconCursor, IconEye, IconGlobe, IconInfo, IconMoney, IconSearch, IconTarget, IconUsers } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import type { MetricDef } from "@/lib/metrics";
import { Note, Segmented } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { workspaceHref } from "@/components/AppShell";
import { IntelligenceSummary } from "./Summary";

const TRAFFIC = "var(--c-traffic)";
const ENGAGED = "var(--c-growth)";
const NEW = "var(--c-conv)";
const SEARCH = "var(--c-revenue)";
const CHANNEL_COLORS = ["var(--c-traffic)", "var(--c-growth)", "var(--c-conv)", "var(--c-revenue)", "var(--c-spend)", "var(--c-attention)", "var(--line-strong)"];

function cardDef(kind: "count" | "pct" | "money" | "position", direction: MetricDef["direction"], currency: string | null = null): MetricDef {
  const fmt = (v: unknown) =>
    kind === "money" ? money(v as number, currency) : kind === "pct" ? pct(v as number, 1) : kind === "position" ? Number(v).toFixed(1) : num(v as number);
  return { direction, count: kind === "count", fmt, short: fmt } as unknown as MetricDef;
}

function change(cur: number | null | undefined, prev: number | null | undefined): Change | null {
  return countChange(cur ?? null, prev ?? null);
}

export function useWebsite(workspaceId: string, range: Range, limit = 10) {
  const [data, setData] = useState<WebsiteSummary | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setError(null);
    api
      .website(workspaceId, range.start, range.end, limit)
      .then((d) => live && setData(d))
      .catch((err) => live && setError(handleError(err, "Could not load website figures.")));
    return () => {
      live = false;
    };
  }, [workspaceId, range.start, range.end, limit]);
  return { data, error };
}

function ConnectCard({ workspaceId, canManage, product }: { workspaceId: string; canManage: boolean; product: "analytics" | "search_console" | "both" }) {
  const both = product === "both";
  const title = both ? "Connect Google Analytics and Search Console" : product === "analytics" ? "Connect Google Analytics" : "Connect Search Console";
  const text = both
    ? "See website sessions, where visitors come from, your best landing pages and key events from Google Analytics 4, and the searches that bring people to your site from Google Search Console."
    : product === "analytics"
      ? "See sessions, channels, landing pages and key events from Google Analytics 4, next to your organic search figures."
      : "See which Google searches show your site, how often people click and your average position.";
  return (
    <section className="card">
      <div className="empty" style={{ padding: both ? "48px 24px" : "28px 24px" }}>
        <span className="icon-sq lg" style={{ color: TRAFFIC }}>
          {product === "search_console" ? <IconSearch size={22} /> : <IconGlobe size={22} />}
        </span>
        <h2 style={{ marginTop: 12 }}>{title}</h2>
        <p className="small muted" style={{ maxWidth: 560, margin: "6px auto 16px" }}>
          {text} Read-only: getmatics never changes your Google settings.
        </p>
        {canManage ? (
          <a className="btn btn-primary" href={`${workspaceHref(workspaceId, "data")}#${product === "search_console" ? "search_console" : "analytics"}`}>
            {both ? "Go to Integrations" : title}
          </a>
        ) : (
          <span className="small muted">Ask someone who manages this workspace to connect it.</span>
        )}
      </div>
    </section>
  );
}

function Picker<T extends { name: string }>({ items, value, onChange, label }: { items: T[]; value: number; onChange: (i: number) => void; label: string }) {
  if (items.length < 2) return null;
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(Number(e.target.value))}>
      {items.map((p, i) => (
        <option key={p.name + i} value={i}>
          {p.name}
        </option>
      ))}
    </select>
  );
}

function GaCards({ p, compareLabel, compact = false }: { p: GaProperty; compareLabel: string; compact?: boolean }) {
  const t = p.totals;
  const v = p.previous;
  const daily = p.daily ?? [];
  const cards: ReactNode[] = [
    <StatCard
      key="sessions"
      hero
      def={cardDef("count", "up")}
      icon={<IconGlobe />}
      label="Sessions"
      value={num(t.sessions)}
      change={change(t.sessions, v.sessions)}
      color={TRAFFIC}
      spark={daily.map((d) => d.sessions)}
      compareLabel={compareLabel}
      tip="Visits to the site, as Google Analytics counts them."
    />,
    <StatCard
      key="engagement"
      def={cardDef("pct", "up")}
      icon={<IconEye />}
      label="Engagement rate"
      value={t.engagement_rate == null ? "—" : pct(t.engagement_rate, 1)}
      change={change(t.engagement_rate, v.engagement_rate)}
      color={ENGAGED}
      compareLabel={compareLabel}
      tip="Engaged sessions / sessions. Engaged: 10 seconds or more, a key event, or 2+ pages viewed."
    />,
    <StatCard
      key="new"
      def={cardDef("count", "up")}
      icon={<IconUsers />}
      label="New users"
      value={num(t.new_users)}
      change={change(t.new_users, v.new_users)}
      color={NEW}
      spark={daily.map((d) => d.new_users)}
      compareLabel={compareLabel}
      tip="People who visited for the first time."
    />,
    <StatCard
      key="key"
      def={cardDef("count", "up")}
      icon={<IconTarget />}
      label="Key events"
      value={num(t.key_events)}
      change={change(t.key_events, v.key_events)}
      color={NEW}
      spark={daily.map((d) => d.key_events)}
      compareLabel={compareLabel}
      tip="Events marked as key events in Google Analytics (formerly 'conversions'). What they mean depends on the property's set-up."
    />,
  ];
  if (!compact) {
    cards.push(
      <StatCard
        key="views"
        def={cardDef("count", "up")}
        icon={<IconBars />}
        label="Page views"
        value={num(t.page_views)}
        change={change(t.page_views, v.page_views)}
        color={TRAFFIC}
        compareLabel={compareLabel}
      />,
      <StatCard
        key="time"
        def={cardDef("count", "up")}
        icon={<IconEye />}
        label="Engagement time / session"
        value={t.avg_engagement_seconds_per_session == null ? "—" : `${Math.floor(t.avg_engagement_seconds_per_session / 60)}m ${Math.round(t.avg_engagement_seconds_per_session % 60)}s`}
        change={change(t.avg_engagement_seconds_per_session, v.avg_engagement_seconds_per_session)}
        color={ENGAGED}
        compareLabel={compareLabel}
        tip="Time the site was in focus, per session."
      />,
      <StatCard
        key="tx"
        def={cardDef("count", "up")}
        icon={<IconTarget />}
        label="Transactions (GA4)"
        value={num(t.transactions)}
        change={change(t.transactions, v.transactions)}
        color={SEARCH}
        compareLabel={compareLabel}
        tip="Purchases recorded by the site's Google Analytics ecommerce tags. Shopify's orders are the verified figure."
      />,
      <StatCard
        key="rev"
        def={cardDef("money", "up", p.currency)}
        currency={p.currency}
        icon={<IconMoney />}
        label="Revenue (GA4)"
        value={money(t.revenue, p.currency)}
        change={change(t.revenue, v.revenue)}
        color={SEARCH}
        compareLabel={compareLabel}
        tip="Purchase revenue as Google Analytics records it, not verified sales."
      />,
    );
  }
  return <div className="stat-grid">{cards}</div>;
}

function GaSection({ p, compareLabel, range }: { p: GaProperty; compareLabel: string; range: Range }) {
  const [hidden, toggle] = useToggleSet();
  const daily = p.daily ?? [];
  const channels = p.channels.filter((c) => c.sessions > 0);
  const maxPage = Math.max(1, ...p.landing_pages.map((r) => r.sessions));
  return (
    <div className="stack">
      <GaCards p={p} compareLabel={compareLabel} />
      <div className="grid-12">
        <div className="span-8">
          <ChartCard
            title="Sessions by day"
            subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} · ${p.time_zone ?? "property time zone"}`}
            csv={() => ({
              headers: ["Date", "Sessions", "Engaged sessions", "New users", "Key events"],
              rows: daily.map((d) => [d.day, d.sessions, d.engaged_sessions, d.new_users, d.key_events]),
            })}
            filename="website-sessions"
          >
            {(big) => (
              <>
                <div className="chart-head-value">
                  <strong>{num(p.totals.sessions)}</strong>
                  <span className="small muted">sessions</span>
                  <span className="grow" />
                  <Legend
                    items={[
                      { key: "sessions", label: "Sessions", color: TRAFFIC },
                      { key: "engaged", label: "Engaged sessions", color: ENGAGED },
                      { key: "new", label: "New users", color: NEW },
                    ]}
                    hidden={hidden}
                    onToggle={toggle}
                  />
                </div>
                <LineChart
                  labels={daily.map((d) => d.day)}
                  series={[
                    { key: "sessions", label: "Sessions", color: TRAFFIC, values: daily.map((d) => d.sessions) },
                    { key: "engaged", label: "Engaged sessions", color: ENGAGED, values: daily.map((d) => d.engaged_sessions) },
                    { key: "new", label: "New users", color: NEW, values: daily.map((d) => d.new_users) },
                  ]}
                  hidden={hidden}
                  format={(v) => num(v)}
                  axisFormat={countAxis}
                  labelFormat={(s) => fmtDay(s)}
                  tooltipLabel={(s) => fmtDay(s, true)}
                  height={big ? 460 : 260}
                />
              </>
            )}
          </ChartCard>
        </div>
        <div className="span-4">
          <ChartCard
            title="Sessions by channel"
            subtitle="Google Analytics default channel group"
            csv={() => ({
              headers: ["Channel", "Sessions", "Engaged sessions", "Key events", `Revenue (${p.currency ?? ""})`],
              rows: p.channels.map((c) => [c.name, c.sessions, c.engaged_sessions, c.key_events, c.revenue]),
            })}
            filename="website-channels"
          >
            {(big) =>
              channels.length ? (
                <Donut
                  items={channels.slice(0, 6).map((c, i) => ({ key: c.name, label: c.name, value: c.sessions, color: CHANNEL_COLORS[i], display: num(c.sessions), sub: `${num(c.key_events)} key events` }))}
                  center={num(p.totals.sessions, 0, { compact: true })}
                  centerLabel="sessions"
                  size={big ? 280 : 160}
                />
              ) : (
                <p className="small muted">No sessions in this period.</p>
              )
            }
          </ChartCard>
        </div>
      </div>
      <div className="grid-12">
        <div className="span-7">
          <section className="card">
            <div className="card-head">
              <h2>Top landing pages</h2>
              <span className="xsmall muted">By sessions</span>
            </div>
            <div className="table-wrap scroll">
              <table className="data">
                <thead>
                  <tr>
                    <th>Landing page</th>
                    <th className="num">Sessions</th>
                    <th className="num hide-sm">Engagement</th>
                    <th className="num">Key events</th>
                    <th className="num hide-sm">Revenue (GA4)</th>
                  </tr>
                </thead>
                <tbody>
                  {p.landing_pages.map((r) => (
                    <tr key={r.name}>
                      <td className="name">
                        <span className="truncate" style={{ display: "block", maxWidth: 320 }} title={r.name}>
                          {r.name}
                        </span>
                        <div className="bar-inline" style={{ width: `${(r.sessions / maxPage) * 100}%`, background: TRAFFIC }} />
                      </td>
                      <td className="num">{num(r.sessions)}</td>
                      <td className="num hide-sm">{r.engagement_rate == null ? "—" : pct(r.engagement_rate, 0)}</td>
                      <td className="num">{num(r.key_events)}</td>
                      <td className="num hide-sm">{money(r.revenue, p.currency)}</td>
                    </tr>
                  ))}
                  {p.landing_pages.length === 0 && (
                    <tr>
                      <td colSpan={5} className="muted small">
                        No sessions in this period.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </section>
        </div>
        <div className="span-5">
          <section className="card" style={{ height: "100%" }}>
            <div className="card-head">
              <h2>Top sources</h2>
              <span className="xsmall muted">Source / medium, by sessions</span>
            </div>
            <div className="card-body">
              <HBars
                color={TRAFFIC}
                items={p.sources.map((r) => ({ key: r.name, label: r.name, value: r.sessions, display: num(r.sessions), title: `${r.name}: ${num(r.sessions)} sessions, ${num(r.key_events)} key events` }))}
              />
              {p.sources.length === 0 && <p className="small muted">No sessions in this period.</p>}
            </div>
          </section>
        </div>
      </div>
    </div>
  );
}

type GscMetric = "clicks" | "impressions" | "ctr" | "position";

function GscCards({ s, compareLabel }: { s: GscSite; compareLabel: string }) {
  const t = s.totals;
  const v = s.previous;
  const daily = s.daily ?? [];
  return (
    <div className="stat-grid">
      <StatCard
        hero
        def={cardDef("count", "up")}
        icon={<IconCursor />}
        label="Organic clicks"
        value={num(t.clicks)}
        change={change(t.clicks, v.clicks)}
        color={SEARCH}
        spark={daily.map((d) => d.clicks)}
        compareLabel={compareLabel}
        tip="Clicks from Google web search results to the site (Search Console)."
      />
      <StatCard
        def={cardDef("count", "up")}
        icon={<IconEye />}
        label="Impressions"
        value={num(t.impressions)}
        change={change(t.impressions, v.impressions)}
        color={TRAFFIC}
        spark={daily.map((d) => d.impressions)}
        compareLabel={compareLabel}
        tip="Times the site appeared in Google web search results."
      />
      <StatCard
        def={cardDef("pct", "up")}
        icon={<IconTarget />}
        label="CTR"
        value={t.ctr == null ? "—" : pct(t.ctr, 1)}
        change={change(t.ctr, v.ctr)}
        color={ENGAGED}
        compareLabel={compareLabel}
        tip="Clicks / impressions."
      />
      <StatCard
        def={cardDef("position", "down")}
        icon={<IconBars />}
        label="Average position"
        value={t.position == null ? "—" : t.position.toFixed(1)}
        change={change(t.position, v.position)}
        color={NEW}
        compareLabel={compareLabel}
        tip="Average top position in Google results, weighted by impressions. Lower is better (1 = first)."
      />
    </div>
  );
}

function GscTable({ title, rows, label }: { title: string; rows: GscSite["queries"]; label: string }) {
  const max = Math.max(1, ...rows.map((r) => r.clicks));
  return (
    <section className="card" style={{ height: "100%" }}>
      <div className="card-head">
        <h2>{title}</h2>
        <span className="xsmall muted">By clicks</span>
      </div>
      <div className="table-wrap scroll">
        <table className="data">
          <thead>
            <tr>
              <th>{label}</th>
              <th className="num">Clicks</th>
              <th className="num hide-sm">Impr.</th>
              <th className="num hide-sm">CTR</th>
              <th className="num">Position</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.name}>
                <td className="name">
                  <span className="truncate" style={{ display: "block", maxWidth: 260 }} title={r.name}>
                    {label === "Page" ? r.name.replace(/^https?:\/\/[^/]+/, "") || "/" : r.name}
                  </span>
                  <div className="bar-inline" style={{ width: `${(r.clicks / max) * 100}%`, background: SEARCH }} />
                </td>
                <td className="num">{num(r.clicks)}</td>
                <td className="num hide-sm">{num(r.impressions)}</td>
                <td className="num hide-sm">{r.ctr == null ? "—" : pct(r.ctr, 1)}</td>
                <td className="num">{r.position == null ? "—" : r.position.toFixed(1)}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={5} className="muted small">
                  Nothing in this period.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function GscSection({ s, compareLabel, range }: { s: GscSite; compareLabel: string; range: Range }) {
  const [metric, setMetric] = useState<GscMetric>("clicks");
  const daily = s.daily ?? [];
  const label = { clicks: "Clicks", impressions: "Impressions", ctr: "CTR", position: "Average position" }[metric];
  const fmt = (v: number | null) => (v == null ? "—" : metric === "ctr" ? pct(v, 1) : metric === "position" ? v.toFixed(1) : num(v));
  return (
    <div className="stack">
      <GscCards s={s} compareLabel={compareLabel} />
      <ChartCard
        title={`${label} by day`}
        subtitle={`${fmtDay(range.start, true)} – ${fmtDay(range.end, true)} · Pacific Time, as Search Console reports${s.latest_day_with_data ? ` · data up to ${fmtDay(s.latest_day_with_data, true)}` : ""}`}
        extra={
          <Segmented
            label="Metric"
            value={metric}
            options={[
              { value: "clicks", label: "Clicks" },
              { value: "impressions", label: "Impressions" },
              { value: "ctr", label: "CTR" },
              { value: "position", label: "Position" },
            ]}
            onChange={setMetric}
          />
        }
        csv={() => ({ headers: ["Date", "Clicks", "Impressions", "CTR", "Average position"], rows: daily.map((d) => [d.day, d.clicks, d.impressions, d.ctr, d.position]) })}
        filename="organic-search"
      >
        {(big) => (
          <LineChart
            labels={daily.map((d) => d.day)}
            series={[{ key: metric, label, color: metric === "position" ? NEW : SEARCH, values: daily.map((d) => d[metric]) }]}
            format={fmt}
            axisFormat={(v) => (metric === "ctr" ? pct(v, 0) : metric === "position" ? v.toFixed(0) : countAxis(v))}
            labelFormat={(x) => fmtDay(x)}
            tooltipLabel={(x) => fmtDay(x, true)}
            height={big ? 460 : 240}
          />
        )}
      </ChartCard>
      <div className="grid-12">
        <div className="span-6">
          <GscTable title="Top search queries" rows={s.queries} label="Query" />
        </div>
        <div className="span-6">
          <GscTable title="Top pages" rows={s.pages} label="Page" />
        </div>
      </div>
    </div>
  );
}

export function WebsiteView({ workspaceId, range, head, canManage }: { workspaceId: string; range: Range; head: ReactNode; canManage: boolean }) {
  const { data, error } = useWebsite(workspaceId, range);
  const [gaIdx, setGaIdx] = useState(0);
  const [scIdx, setScIdx] = useState(0);
  if (error) {
    return (
      <>
        {head}
        <ErrorState message={error} />
      </>
    );
  }
  if (!data) {
    return (
      <>
        {head}
        <LoadingState />
      </>
    );
  }
  const props = data.analytics.properties;
  const sites = data.search.sites;
  if (props.length === 0 && sites.length === 0) {
    return (
      <>
        {head}
        <ConnectCard workspaceId={workspaceId} canManage={canManage} product="both" />
      </>
    );
  }
  const compareLabel = `vs ${fmtDay(data.previous_period.start)} – ${fmtDay(data.previous_period.end)}`;
  const p = props[Math.min(gaIdx, props.length - 1)];
  const s = sites[Math.min(scIdx, sites.length - 1)];
  return (
    <>
      {head}
      <div className="stack">
        <IntelligenceSummary workspaceId={workspaceId} page="website" range={range} />
        {data.warnings.map((w) => (
          <Note key={w} tone="neutral" icon={<IconInfo />} title={w.split(": ")[0]}>
            {w.includes(": ") ? w.slice(w.indexOf(": ") + 2).replace(/^./, (c) => c.toUpperCase()) : null}
          </Note>
        ))}
        <div className="spread" id="traffic">
          <h2 className="section-title" style={{ margin: 0 }}>
            Website traffic <span className="xsmall muted" style={{ fontWeight: 400 }}>· Google Analytics{p ? ` · ${p.name}` : ""}</span>
          </h2>
          <Picker items={props} value={gaIdx} onChange={setGaIdx} label="Google Analytics property" />
        </div>
        {p ? <GaSection p={p} compareLabel={compareLabel} range={range} /> : <ConnectCard workspaceId={workspaceId} canManage={canManage} product="analytics" />}
        <div className="spread" id="search" style={{ marginTop: 8 }}>
          <h2 className="section-title" style={{ margin: 0 }}>
            Organic search <span className="xsmall muted" style={{ fontWeight: 400 }}>· Search Console{s ? ` · ${s.name}` : ""}</span>
          </h2>
          <Picker items={sites} value={scIdx} onChange={setScIdx} label="Search Console site" />
        </div>
        {s ? <GscSection s={s} compareLabel={compareLabel} range={range} /> : <ConnectCard workspaceId={workspaceId} canManage={canManage} product="search_console" />}
        <p className="xsmall muted">
          <IconInfo size={12} style={{ verticalAlign: -2 }} /> {data.analytics.source}; {data.search.source}. Key events and GA4 revenue are what the site&apos;s tags record, not verified sales. Search Console figures
          for the last 2-3 days are preliminary, and its query and page lists leave out anonymised queries.
        </p>
      </div>
    </>
  );
}

/** Compact website strip for Overview (only when GA4 or Search Console is connected). */
export function WebsiteStrip({ workspaceId, range }: { workspaceId: string; range: Range }) {
  const { data } = useWebsite(workspaceId, range, 1);
  if (!data) return null;
  const p = data.analytics.properties[0];
  const s = data.search.sites[0];
  if (!p && !s) return null;
  const compareLabel = `vs ${fmtDay(data.previous_period.start)} – ${fmtDay(data.previous_period.end)}`;
  const cards: ReactNode[] = [];
  if (p) {
    cards.push(
      <StatCard key="s" def={cardDef("count", "up")} icon={<IconGlobe />} label="Website sessions" value={num(p.totals.sessions)} change={change(p.totals.sessions, p.previous.sessions)} color={TRAFFIC} spark={(p.daily ?? []).map((d) => d.sessions)} compareLabel={compareLabel} />,
      <StatCard key="k" def={cardDef("count", "up")} icon={<IconTarget />} label="Key events (GA4)" value={num(p.totals.key_events)} change={change(p.totals.key_events, p.previous.key_events)} color={NEW} compareLabel={compareLabel} />,
    );
  }
  if (s) {
    cards.push(
      <StatCard key="c" def={cardDef("count", "up")} icon={<IconCursor />} label="Organic clicks" value={num(s.totals.clicks)} change={change(s.totals.clicks, s.previous.clicks)} color={SEARCH} spark={(s.daily ?? []).map((d) => d.clicks)} compareLabel={compareLabel} />,
      <StatCard key="p" def={cardDef("position", "down")} icon={<IconBars />} label="Avg. search position" value={s.totals.position == null ? "—" : s.totals.position.toFixed(1)} change={change(s.totals.position, s.previous.position)} color={NEW} compareLabel={compareLabel} />,
    );
  }
  return (
    <section className="stack" style={{ gap: 10 }}>
      <div className="spread">
        <h2 className="section-title" style={{ margin: 0 }}>
          Website and search{" "}
          <span className="xsmall muted" style={{ fontWeight: 400 }}>
            · {[p && "Google Analytics", s && "Search Console"].filter(Boolean).join(" and ")}
          </span>
        </h2>
        <a className="btn btn-ghost btn-sm" href={workspaceHref(workspaceId, "website")}>
          Open Website
        </a>
      </div>
      <div className="stat-grid">{cards}</div>
    </section>
  );
}
