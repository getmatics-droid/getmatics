"use client";

/*
 * Sales: "What did the store actually sell, and did advertising pay for itself?"
 *
 * Verified sales from Shopify (net sales = gross - discounts - refunds; no shipping,
 * no tax), with ad spend beside it: total ROAS = net sales / ad spend, ad spend
 * per new customer, and estimated profit after product cost, ad spend and the costs the
 * owner entered. Missing costs are named; they are never counted as zero.
 */

import Link from "next/link";
import { ReactNode, useEffect, useState } from "react";
import { AdPlatform, PLATFORM_LABEL, api, Change, StoreSales, StoreSalesCurrency, StoreTotals } from "@/lib/api";
import { fmtDay, money, moneyAxis, num, pct } from "@/lib/format";
import { handleError } from "@/lib/session";
import { ChartCard, countChange, Donut, Legend, LineChart, StatCard, useToggleSet } from "@/components/viz";
import { IconAlert, IconBox, IconCart, IconMoney, IconUsers, IconBars, IconWallet, IconInfo } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import type { MetricDef } from "@/lib/metrics";
import { Note } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { IntelligenceSummary } from "./Summary";
import { workspaceHref } from "@/components/AppShell";
import type { Compare } from "@/lib/periods";

const REVENUE = "var(--c-revenue)";
const SPEND = "var(--c-spend)";

function moneyChange(cur: number | null | undefined, prev: number | null | undefined): Change | null {
  return countChange(cur ?? null, prev ?? null);
}

/** Formats the "was …" and arrow pills on the cards: money as money, better/worse colours. */
function cardDef(kind: "money" | "count" | "ratio", direction: MetricDef["direction"]): MetricDef {
  const fmt = (v: unknown, c: string | null) =>
    kind === "money" ? money(v as number, c) : kind === "ratio" ? `${Number(v).toFixed(2)}x` : num(v as number);
  return { direction, count: kind === "count", fmt, short: fmt } as unknown as MetricDef;
}

/** Store orders refresh every 30 minutes, so "last N days" on the Sales tab runs to today. */
export function storeRange(range: Range): Range {
  if (!["last7", "last30", "last90", "last365"].includes(range.preset)) return range;
  const shift = (d: string) => {
    const x = new Date(`${d}T12:00:00`);
    x.setDate(x.getDate() + 1);
    return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  };
  return { ...range, start: shift(range.start), end: shift(range.end) };
}

export function useSales(workspaceId: string, range: Range, products = 10, compare: Compare = "previous", version = 0) {
  const [data, setData] = useState<StoreSales | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    setError(null);
    api
      .sales(workspaceId, range.start, range.end, products, compare)
      .then((d) => live && setData(d))
      .catch((err) => live && setError(handleError(err, "Could not load store sales.")));
    return () => {
      live = false;
    };
  }, [workspaceId, range.start, range.end, products, compare, version]);
  return { data, error };
}

function NoStore({ workspaceId, canManage }: { workspaceId: string; canManage: boolean }) {
  return (
    <section className="card">
      <div className="empty" style={{ padding: "48px 24px" }}>
        <span className="icon-sq lg" style={{ color: "var(--c-growth)" }}>
          <IconCart size={22} />
        </span>
        <h2 style={{ marginTop: 12 }}>Connect your Shopify store</h2>
        <p className="small muted" style={{ maxWidth: 520, margin: "6px auto 16px" }}>
          See verified sales, average order value, new and returning customers, best-selling products and estimated profit, side by side with your
          ad spend.
        </p>
        {canManage ? (
          <a className="btn btn-primary" href={`${workspaceHref(workspaceId, "data")}#shopify`}>
            Connect Shopify
          </a>
        ) : (
          <span className="small muted">Ask someone who manages this workspace to connect the store.</span>
        )}
      </div>
    </section>
  );
}

function Breakdown({ t, c }: { t: StoreTotals; c: string }) {
  const rows: [string, number, string?][] = [
    ["Gross sales", t.gross_sales],
    ["Discounts", -t.discounts],
    ["Refunds", -t.refunds, "By refund date, including any refunded shipping or tax"],
  ];
  const max = Math.max(1, t.gross_sales);
  return (
    <section className="card" style={{ height: "100%" }}>
      <div className="card-head">
        <h2>From gross to net sales</h2>
      </div>
      <div className="card-body stack" style={{ gap: 12 }}>
        {rows.map(([label, v, tip]) => (
          <div key={label} title={tip}>
            <div className="spread small">
              <span>{label}</span>
              <span className="tabular">{money(v, c)}</span>
            </div>
            <div className="meter" style={{ marginTop: 6 }}>
              <div style={{ width: `${(Math.abs(v) / max) * 100}%`, background: v < 0 ? "var(--c-decline)" : REVENUE }} />
            </div>
          </div>
        ))}
        <div className="spread" style={{ borderTop: "1px solid var(--line)", paddingTop: 10 }}>
          <strong>Net sales</strong>
          <strong className="tabular">{money(t.net_sales, c)}</strong>
        </div>
        <div className="xsmall muted">
          Shipping {money(t.shipping, c)} and tax {money(t.tax, c)} were charged on top and are not counted as sales.
        </div>
      </div>
    </section>
  );
}

function Customers({ t }: { t: StoreTotals }) {
  const total = t.new_customers + t.returning_customers;
  return (
    <section className="card" style={{ height: "100%" }}>
      <div className="card-head">
        <h2>Customers</h2>
        <span className="xsmall muted">{num(t.customers)} bought</span>
      </div>
      <div className="card-body">
        {total ? (
          <Donut
            items={[
              { key: "new", label: "New", value: t.new_customers, display: num(t.new_customers), color: REVENUE },
              { key: "returning", label: "Returning", value: t.returning_customers, display: num(t.returning_customers), color: "var(--c-conv)" },
            ]}
            center={pct(t.returning_order_share ?? 0, 0)}
            centerLabel="returning orders"
            size={150}
          />
        ) : (
          <p className="small muted">No orders with a customer in this period.</p>
        )}
        <p className="xsmall muted" style={{ marginTop: 10 }}>
          New means the customer&apos;s first order in the history getmatics has imported.
        </p>
      </div>
    </section>
  );
}

function Products({ c, cur }: { c: string; cur: StoreSalesCurrency }) {
  const rows = cur.top_products;
  const max = Math.max(1, ...rows.map((r) => r.net_sales));
  return (
    <section className="card">
      <div className="card-head">
        <h2>Best-selling products</h2>
        <span className="xsmall muted">By net sales</span>
      </div>
      <div className="table-wrap scroll">
        <table className="data">
          <thead>
            <tr>
              <th>Product</th>
              <th className="num">Units</th>
              <th className="num">Net sales</th>
              <th className="num hide-sm">Product cost</th>
              <th className="num">Gross profit</th>
              <th className="num hide-sm">Margin</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((p) => (
              <tr key={p.product}>
                <td className="name">
                  <span className="truncate" style={{ display: "block", maxWidth: 280 }}>
                    {p.product}
                  </span>
                  <div className="bar-inline" style={{ width: `${(p.net_sales / max) * 100}%`, background: REVENUE }} />
                </td>
                <td className="num">{num(p.units)}</td>
                <td className="num">{money(p.net_sales, c)}</td>
                <td className="num hide-sm">{p.product_cost == null ? <span className="muted" title="No cost per item in Shopify">Missing</span> : money(p.product_cost, c)}</td>
                <td className="num">{p.gross_profit == null ? <span className="muted">—</span> : money(p.gross_profit, c)}</td>
                <td className="num hide-sm">{p.margin == null ? <span className="muted">—</span> : pct(p.margin, 0)}</td>
              </tr>
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={6} className="muted small">
                  No products sold in this period.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      <div className="xsmall muted" style={{ padding: "10px 20px 16px" }}>
        Gross profit = net sales − units × cost per item, before ad spend and other costs.
      </div>
    </section>
  );
}

function Channels({ c, cur }: { c: string; cur: StoreSalesCurrency }) {
  const rows = cur.channels;
  const max = Math.max(1, ...rows.map((r) => r.sales));
  return (
    <section className="card" style={{ height: "100%" }}>
      <div className="card-head">
        <h2>Where orders came from</h2>
        <span className="xsmall muted">Last visit before the order</span>
      </div>
      <div className="card-body stack" style={{ gap: 10 }}>
        {rows.map((r) => (
          <div key={r.source}>
            <div className="spread small">
              <span className="truncate">{r.source}</span>
              <span className="tabular">
                {money(r.sales, c)} <span className="muted">· {num(r.orders)}</span>
              </span>
            </div>
            <div className="meter" style={{ marginTop: 5 }}>
              <div style={{ width: `${(r.sales / max) * 100}%`, background: REVENUE }} />
            </div>
          </div>
        ))}
        {rows.length === 0 && <p className="small muted">No orders in this period.</p>}
        <p className="xsmall muted">UTM source / medium when the visit had them, otherwise the referrer or sales channel Shopify recorded.</p>
      </div>
    </section>
  );
}

export function SalesCards({ cur, compareLabel, compact = false }: { cur: StoreSalesCurrency; compareLabel: string; compact?: boolean }) {
  const t = cur.totals;
  const p = cur.previous;
  const b = cur.blended;
  const pb = cur.previous_blended;
  const c = cur.currency;
  const daily = cur.daily ?? [];
  const cards: ReactNode[] = [
    <StatCard
      key="net"
      def={cardDef("money", "up")}
      currency={c}
      hero
      icon={<IconMoney />}
      label="Net sales"
      value={money(t.net_sales, c)}
      change={moneyChange(t.net_sales, p.net_sales)}
      color={REVENUE}
      spark={daily.map((d) => d.net_sales)}
      compareLabel={compareLabel}
      tip="Gross sales minus discounts and refunds, without shipping and tax (Shopify)."
    />,
    <StatCard
      key="orders"
      def={cardDef("count", "up")}
      currency={c}
      icon={<IconCart />}
      label="Orders"
      value={num(t.orders)}
      change={countChange(t.orders, p.orders)}
      color={REVENUE}
      spark={daily.map((d) => d.orders)}
      compareLabel={compareLabel}
      tip="Orders placed, without test and cancelled orders."
    />,
    <StatCard
      key="roas"
      def={cardDef("ratio", "up")}
      currency={c}
      icon={<IconBars />}
      label="Total ROAS"
      value={b.total_roas == null ? "—" : `${b.total_roas.toFixed(2)}x`}
      change={b.total_roas == null ? null : moneyChange(b.total_roas, pb.total_roas)}
      sub={b.total_roas == null ? <span className="xsmall muted">Needs ad spend in {c}</span> : undefined}
      color="var(--c-traffic)"
      compareLabel={compareLabel}
      tip="Store net sales divided by ad spend. Counts every sale, whatever brought it."
    />,
    compact ? null : <StatCard
      key="profit"
      def={cardDef("money", "up")}
      currency={c}
      icon={<IconWallet />}
      label="Estimated profit"
      value={b.estimated_profit == null ? "—" : money(b.estimated_profit, c)}
      change={b.estimated_profit == null ? null : moneyChange(b.estimated_profit, pb.estimated_profit)}
      sub={
        b.estimated_profit == null ? (
          <span className="xsmall muted">{cur.profit.status === "needs_product_costs" ? `${pct(t.cost_coverage ?? 0, 0)} of sales have a cost` : cur.profit.status === "importing" ? "Orders are importing" : "Not available for this period"}</span>
        ) : cur.profit.not_comparable ? (
          <span className="xsmall muted">{cur.profit.rough ? "Rough estimate" : "No fair comparison"}</span>
        ) : undefined
      }
      color="var(--c-growth)"
      compareLabel={compareLabel}
      tip={cur.profit.basis ? `Net sales ${cur.profit.basis}.` : "Net sales minus product cost, ad spend and the costs you entered."}
    />,
  ];
  // On the Overview, profit has its own card above.
  cards.push(
      <StatCard
        key="aov"
      def={cardDef("money", "up")}
      currency={c}
        icon={<IconBox />}
        label="Average order"
        value={money(t.average_order_value, c)}
        change={moneyChange(t.average_order_value, p.average_order_value)}
        color={REVENUE}
        compareLabel={compareLabel}
        tip="(Gross sales − discounts) / orders."
      />,
  );
  if (!compact) {
    cards.push(
      <StatCard
        key="new"
      def={cardDef("count", "up")}
      currency={c}
        icon={<IconUsers />}
        label="New customers"
        value={num(t.new_customers)}
        change={countChange(t.new_customers, p.new_customers)}
        color="var(--c-conv)"
        compareLabel={compareLabel}
        tip="Customers whose first order in the imported history falls in this period."
      />,
      <StatCard
        key="cac"
      def={cardDef("money", "down")}
      currency={c}
        icon={<IconWallet />}
        label="Ad spend per new customer"
        value={b.cost_per_new_customer == null ? "—" : money(b.cost_per_new_customer, c)}
        change={b.cost_per_new_customer == null ? null : moneyChange(b.cost_per_new_customer, pb.cost_per_new_customer)}
        color={SPEND}
        compareLabel={compareLabel}
        tip="Ad spend / new customers. Higher is worse."
      />,
      <StatCard
        key="spend"
      def={cardDef("money", "neutral")}
      currency={c}
        icon={<IconWallet />}
        label="Ad spend"
        value={b.ad_spend == null ? "—" : money(b.ad_spend, c)}
        change={b.ad_spend == null ? null : moneyChange(b.ad_spend, pb.ad_spend)}
        sub={b.ad_spend_share_of_sales != null ? <span className="xsmall muted">{pct(b.ad_spend_share_of_sales, 0)} of net sales</span> : undefined}
        color={SPEND}
        compareLabel={compareLabel}
      />,
    );
  }
  return <div className="stat-grid">{cards}</div>;
}

export function SalesView({
  workspaceId,
  range,
  head,
  canManage,
}: {
  workspaceId: string;
  range: Range;
  head: ReactNode;
  canManage: boolean;
}) {
  const shown = storeRange(range);
  const { data, error } = useSales(workspaceId, shown);
  const [hidden, toggle] = useToggleSet();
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
  if (data.stores.length === 0) {
    return (
      <>
        {head}
        <NoStore workspaceId={workspaceId} canManage={canManage} />
      </>
    );
  }
  const compareLabel = `vs ${fmtDay(data.previous_period.start)} – ${fmtDay(data.previous_period.end)}`;
  return (
    <>
      {head}
      <div className="stack">
        <IntelligenceSummary workspaceId={workspaceId} page="sales" range={shown} />
        {data.warnings.map((w) => {
          const cut = w.search(/[,;] /);
          const title = cut < 0 ? w : w.slice(0, cut);
          const rest = cut < 0 ? "" : w.slice(cut + 2);
          return (
            <Note key={w} tone="neutral" icon={<IconInfo />} title={title}>
              {rest ? rest.charAt(0).toUpperCase() + rest.slice(1) : null}
            </Note>
          );
        })}
        {data.currencies.map((cur) => {
          const c = cur.currency;
          const daily = cur.daily ?? [];
          return (
            <div key={c} className="stack">
              {data.currencies.length > 1 && <h2 className="section-title">Stores in {c}</h2>}
              <SalesCards cur={cur} compareLabel={compareLabel} />
              <div className="grid-12">
                <div className="span-8">
                  <ChartCard
                    title="Net sales and ad spend"
                    subtitle={`${fmtDay(shown.start, true)} – ${fmtDay(shown.end, true)} by day${shown.end !== range.end ? " (including today)" : ""}`}
                    csv={() => ({
                      headers: ["Date", `Net sales (${c})`, "Orders", `Refunds (${c})`, `Ad spend (${c})`],
                      rows: daily.map((d) => [d.date, d.net_sales, d.orders, d.refunds, d.ad_spend]),
                    })}
                    filename="sales-and-spend"
                  >
                    {(big) => (
                      <>
                        <div className="chart-head-value">
                          <strong>{money(cur.totals.net_sales, c)}</strong>
                          <span className="small muted">net sales</span>
                          <span className="grow" />
                          <Legend
                            items={[
                              { key: "sales", label: "Net sales", color: REVENUE },
                              { key: "spend", label: "Ad spend", color: SPEND },
                            ]}
                            hidden={hidden}
                            onToggle={toggle}
                          />
                        </div>
                        <LineChart
                          labels={daily.map((d) => d.date)}
                          series={[
                            { key: "sales", label: "Net sales", color: REVENUE, values: daily.map((d) => d.net_sales) },
                            { key: "spend", label: "Ad spend", color: SPEND, values: daily.map((d) => d.ad_spend) },
                          ]}
                          hidden={hidden}
                          format={(v) => money(v, c)}
                          axisFormat={(v) => moneyAxis(v, c)}
                          labelFormat={(s) => fmtDay(s)}
                          tooltipLabel={(s) => fmtDay(s, true)}
                          height={big ? 460 : 260}
                        />
                      </>
                    )}
                  </ChartCard>
                </div>
                <div className="span-4">
                  <Breakdown t={cur.totals} c={c} />
                </div>
              </div>
              <Products c={c} cur={cur} />
              <div className="grid-12">
                <div className="span-6">
                  <Channels c={c} cur={cur} />
                </div>
                <div className="span-6">
                  <Customers t={cur.totals} />
                </div>
              </div>
            </div>
          );
        })}
        <p className="xsmall muted">
          <IconAlert size={12} style={{ verticalAlign: -2 }} /> {data.source}. Days follow the store&apos;s time zone, and &ldquo;Last N days&rdquo; include today because orders refresh every 30 minutes. Total ROAS and profit use the
          workspace&apos;s ad spend (Google Ads and Meta Ads) for the same days. <Link href={workspaceHref(workspaceId, "settings", "&section=costs")}>Your costs</Link> decide what profit includes.
        </p>
      </div>
    </>
  );
}

/** Compact store strip for Overview (only when a store is connected). */
export function StoreStrip({ workspaceId, data, platform = "" }: { workspaceId: string; data: StoreSales | null; platform?: string }) {
  if (!data || data.stores.length === 0 || data.currencies.length !== 1) return null;
  const cur = data.currencies[0];
  const compareLabel = `vs ${fmtDay(data.previous_period.start)} – ${fmtDay(data.previous_period.end)}`;
  return (
    <section className="stack" style={{ gap: 10 }}>
      <div className="spread">
        <h2 className="section-title" style={{ margin: 0 }}>
          Store sales <span className="xsmall muted" style={{ fontWeight: 400 }}>· Shopify</span>
        </h2>
        <a className="btn btn-ghost btn-sm" href={workspaceHref(workspaceId, "sales")}>
          Open Sales
        </a>
      </div>
      <SalesCards cur={cur} compareLabel={compareLabel} compact />
      <h2 className="section-title" style={{ margin: "10px 0 0" }}>
        Advertising <span className="xsmall muted" style={{ fontWeight: 400 }}>· {platform ? PLATFORM_LABEL[platform as AdPlatform] : "Google Ads and Meta Ads"}</span>
      </h2>
    </section>
  );
}
