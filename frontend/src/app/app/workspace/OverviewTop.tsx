"use client";

/*
 * The first screen of the Overview: one sentence with what was kept, a question box beside
 * "Fix this week", the key figures as coloured cards, and where each sale went.
 *
 * With a store the sentence is about profit. Without one (or with the page filtered to an
 * account or campaign) it is about the ads: conversion value is never called sales.
 */

import { ReactNode, useRef, useState } from "react";
import type { StoreSales, StoreSalesCurrency } from "@/lib/api";
import { fmtDay, money, moneyAxis, num, pct } from "@/lib/format";
import type { MetricDef } from "@/lib/metrics";
import { bucketLabel, buckets, bucketTooltip, Granularity } from "@/lib/periods";
import { ChartCard, countChange, Donut, HBars, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";
import { Range, rangeLabel } from "@/components/RangePicker";
import { ProfitHow } from "./Profit";

const PROFIT = "var(--c-profit)";
const SALES = "var(--c-revenue)";
const SPEND = "var(--c-spend)";
const REST = "var(--c-rest)";
const OTHER_COSTS = "var(--c-rest-2)";

export function OverviewHero({ headline, ask, fixes }: { headline: ReactNode; ask: ReactNode; fixes: ReactNode }) {
  return (
    <div className={`ov-hero ${ask || fixes ? "" : "plain"}`}>
      <div className="ov-lead">
        <h1>{headline}</h1>
        {ask}
      </div>
      {fixes}
    </div>
  );
}

/** What the store kept, or why that is not known yet. */
export function storeHeadline(cur: StoreSalesCurrency): ReactNode {
  const { profit: p, currency: c, totals } = cur;
  const sales = money(totals.net_sales, c);
  if (p.status === "importing") return "Your orders are still importing";
  if (p.status !== "ok" || p.estimated_profit === null) return <>You sold <em>{sales}</em></>;
  const about = p.rough ? "about " : "";
  if (p.estimated_profit < 0)
    return (
      <>
        You lost {about}<em className="loss">{money(-p.estimated_profit, c)}</em> on {sales} of sales
      </>
    );
  return (
    <>
      You kept {about}<em>{money(p.estimated_profit, c)}</em> from {sales} of sales
    </>
  );
}

// ---------- figure cards ----------

function def(kind: "money" | "count", direction: MetricDef["direction"]): MetricDef {
  const fmt = (v: unknown, c: string | null) => (kind === "money" ? money(v as number, c) : num(v as number));
  return { direction, count: kind === "count", fmt, short: fmt } as unknown as MetricDef;
}

/** The five figures under the headline. Everything else about the store is on Sales. */
export function StoreFigures({ cur, platform, period, against }: { cur: StoreSalesCurrency; platform: string; period: string; against: string }) {
  const { totals: t, previous: p, blended: b, previous_blended: pb, profit, currency: c } = cur;
  const known = profit.status === "ok" && profit.estimated_profit !== null;
  const why = known
    ? profit.not_comparable && "No fair comparison"
    : profit.status === "needs_product_costs"
      ? "Needs product costs"
      : profit.status === "importing"
        ? "Orders are importing"
        : "Not available for this period";
  const shared = { period, compareLabel: against, currency: c };
  return (
    <div className="stat-grid five">
      <StatCard {...shared} label="Estimated profit" tone="profit" value={known ? money(profit.estimated_profit, c) : "—"} change={known ? countChange(profit.estimated_profit, profit.previous_estimated_profit) : null} sub={why || undefined} def={def("money", "up")} color={PROFIT} tip={profit.not_comparable ?? (profit.basis ? `Net sales ${profit.basis}.` : undefined)} />
      <StatCard {...shared} label="Net sales" value={money(t.net_sales, c)} change={countChange(t.net_sales, p.net_sales)} def={def("money", "up")} color={SALES} tip="Gross sales minus discounts and refunds, without shipping and tax (Shopify)." />
      <StatCard {...shared} label="Orders" value={num(t.orders)} change={countChange(t.orders, p.orders)} def={def("count", "up")} color={SALES} tip="Orders placed, without test and cancelled orders." />
      <StatCard
        {...shared}
        label="Ad spend"
        tone="spend"
        period={platform ? `${period}, all platforms` : period}
        value={b.ad_spend == null ? "—" : money(b.ad_spend, c)}
        change={b.ad_spend == null ? null : countChange(b.ad_spend, pb.ad_spend)}
        sub={b.ad_spend == null ? `None in ${c}` : undefined}
        def={def("money", "neutral")}
        color={SPEND}
      />
      <StatCard {...shared} label="New customers" tone="good" value={num(t.new_customers)} change={countChange(t.new_customers, p.new_customers)} def={def("count", "up")} color="var(--c-growth)" tip="Customers whose first order in the imported history falls in this period." />
    </div>
  );
}

// ---------- charts ----------

/** Names inside the bars. Only the first campaigns; the rest are one line. */
export function CampaignBars({ items, rest, onPick }: { items: { key: string; label: string; value: number; display: string }[]; rest?: string; onPick: (key: string) => void }) {
  const max = Math.max(1, ...items.map((i) => i.value));
  return (
    <div className="ov-bars">
      {items.map((i, n) => (
        <button key={i.key} type="button" className={n === 0 ? "first" : ""} onClick={() => onPick(i.key)} title={`${i.label}: ${i.display}. Open in Advertising`}>
          <span className="ov-bar">
            <i style={{ width: `${Math.max(2, (i.value / max) * 100)}%` }} />
            <span className="truncate">{i.label}</span>
          </span>
          <strong className="tabular">{i.display}</strong>
        </button>
      ))}
      {rest && <p className="xsmall muted">{rest}</p>}
    </div>
  );
}

/** Net sales split into what was kept and what it paid for. */
function saleParts(cur: StoreSalesCurrency) {
  const p = cur.profit;
  const line = (k: string) => p.lines.find((l) => l.key === k)?.amount ?? 0;
  const profit = p.estimated_profit ?? 0;
  return {
    sales: line("net_sales"),
    parts: [
      { key: "profit", label: "Profit", value: profit, color: PROFIT },
      { key: "ads", label: "Ads", value: -line("ad_spend"), color: SPEND },
      { key: "products", label: "Products", value: -line("product_cost"), color: REST },
      // What customers paid for shipping lowers what shipping cost.
      { key: "other", label: "Shipping, fees and fixed costs", value: -(line("shipping_income") + line("shipping_cost") + line("payment_fees") + line("fixed_costs")), color: OTHER_COSTS },
    ].filter((x) => Math.abs(x.value) >= 0.005),
  };
}

const LEFT_OUT = { shipping: "shipping", payment_fees: "payment fees", fixed_costs: "fixed costs" } as const;

function leftOut(cur: StoreSalesCurrency): string {
  const p = cur.profit;
  const shares = p.product_cost_shares;
  const uncovered = shares ? 1 - shares.shopify - shares.average_margin : 0;
  if (p.rough && shares) return `Rough estimate: your average margin is used for ${pct(shares.average_margin, 0)} of product sales.`;
  if (uncovered >= 0.005) return `${pct(uncovered, 0)} of product sales have no cost yet, so profit is a little too high.`;
  const off = [...(p.included.ad_spend?.status === "no" ? ["ad spend"] : []), ...(Object.keys(LEFT_OUT) as (keyof typeof LEFT_OUT)[]).filter((k) => p.included[k]?.status === "no").map((k) => LEFT_OUT[k]), "tax"];
  return `Not included: ${off.join(", ")}.`;
}

/** The three charts under the cards, and how profit was worked out. */
export function StoreCharts({ workspaceId, data, cur, range, g, canEdit, campaigns }: { workspaceId: string; data: StoreSales; cur: StoreSalesCurrency; range: Range; g: Granularity; canEdit: boolean; campaigns: ReactNode }) {
  const [hidden, toggle] = useToggleSet();
  const how = useRef<HTMLDetailsElement>(null);
  const [open, setOpen] = useState(false);
  const c = cur.currency;
  const known = cur.profit.status === "ok" && cur.profit.estimated_profit !== null;
  const { sales, parts } = saleParts(cur);
  // A ring needs parts that add up to the sales: not when there is a loss or shipping made money.
  const ring = known && sales > 0 && parts.every((p) => p.value >= 0);
  const daily = cur.daily ?? [];
  const labels = g === "day" ? daily.map((d) => d.date) : buckets(range.start, range.end, g);
  const sum = (key: "net_sales" | "ad_spend") =>
    g === "day"
      ? daily.map((d) => d[key])
      : labels.map((from, i) => {
          const inside = daily.filter((d) => d.date >= from && (i === labels.length - 1 || d.date < labels[i + 1]));
          return inside.length ? inside.reduce((a, d) => a + d[key], 0) : null;
        });
  const net = sum("net_sales");
  const spend = cur.blended.ad_spend == null ? null : sum("ad_spend");
  return (
    <>
      <div className={`ov-charts ${known && campaigns ? "" : known || campaigns ? "two" : "one"}`}>
        {known && (
          <ChartCard
            title="Where each sale goes"
            subtitle="Share of net sales"
            csv={() => ({ headers: ["Part", `Amount (${c})`, "Share of net sales"], rows: parts.map((p) => [p.label, p.value, sales > 0 ? pct(p.value / sales, 1) : null]) })}
            foot={
              <span className="xsmall muted">
                {leftOut(cur)}{" "}
                <button
                  type="button"
                  className="link-btn"
                  onClick={() => {
                    setOpen(true);
                    how.current?.scrollIntoView({ block: "center", behavior: "smooth" });
                    how.current?.querySelector("summary")?.focus({ preventScroll: true });
                  }}
                >
                  How it was worked out
                </button>
              </span>
            }
          >
            {(big) =>
              ring ? (
                <Donut items={parts.map((p) => ({ ...p, display: money(p.value, c) }))} center={pct(cur.profit.estimated_profit! / sales, 1)} centerLabel="kept" size={big ? 300 : 168} />
              ) : (
                <HBars color={SPEND} items={parts.filter((p) => p.key !== "profit" && p.value > 0).map((p) => ({ key: p.key, label: p.label, value: p.value, display: sales > 0 ? pct(p.value / sales, 0) : money(p.value, c) }))} />
              )
            }
          </ChartCard>
        )}
        {campaigns}
        <ChartCard
          title={spend ? "Sales and ad spend" : "Sales"}
          subtitle={`By ${g}`}
          csv={() => ({ headers: ["Date", `Net sales (${c})`, `Ad spend (${c})`], rows: labels.map((l, i) => [l, net[i], spend?.[i] ?? null]) })}
          filename="sales-and-spend"
        >
          {(big) => (
            <>
              <LineChart
                labels={labels}
                series={[{ key: "ov-net", label: "Net sales", color: SALES, values: net }, ...(spend ? [{ key: "ov-spend", label: "Ad spend", color: SPEND, values: spend }] : [])]}
                hidden={hidden}
                format={(v) => money(v, c)}
                axisFormat={(v) => moneyAxis(v, c)}
                labelFormat={bucketLabel(g)}
                tooltipLabel={bucketTooltip(g)}
                openEnd={range.end >= new Date().toLocaleDateString("en-CA")}
                height={big ? 460 : 250}
                smooth
              />
              <div className="ov-key">
                <Legend items={[{ key: "ov-net", label: "Net sales", color: SALES }, ...(spend ? [{ key: "ov-spend", label: "Ad spend", color: SPEND }] : [])]} hidden={hidden} onToggle={toggle} />
              </div>
            </>
          )}
        </ChartCard>
      </div>
      {known && (
        <details className="card ov-how" ref={how} open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
          <summary>
            <strong>How your profit was worked out</strong>{" "}
            <span className="muted">
              {rangeLabel(range)}, compared with {fmtDay(data.previous_period.start)} – {fmtDay(data.previous_period.end)}
            </span>
          </summary>
          <ProfitHow workspaceId={workspaceId} cur={cur} canEdit={canEdit} />
        </details>
      )}
    </>
  );
}
