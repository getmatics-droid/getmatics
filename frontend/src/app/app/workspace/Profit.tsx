"use client";

/*
 * The top of the Overview: estimated profit, the change from the earlier period, and how
 * it was worked out. A cost that was not entered is named with a link to add it, and
 * without product costs there is no figure, only what to do about it.
 */

import Link from "next/link";
import { FormEvent, ReactNode, useState } from "react";
import { api, ProfitLineKey, StoreProfit, StoreSales, StoreSalesCurrency } from "@/lib/api";
import { fmtDay, fmtRange, money, pct } from "@/lib/format";
import { handleError } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { IconAlert, IconExternal, IconInfo, IconWallet } from "@/components/icons";
import { Chip, Note } from "@/components/ui";
import { countChange, DeltaPill } from "@/components/viz";
import type { MetricDef } from "@/lib/metrics";

const LINE_LABEL: Record<ProfitLineKey, string> = {
  net_sales: "Net sales",
  product_cost: "Product cost",
  ad_spend: "Ad spend",
  shipping_income: "Shipping paid by customers",
  shipping_cost: "Shipping paid to the courier",
  payment_fees: "Payment fees",
  fixed_costs: "Fixed monthly costs",
};
const COST_LABEL = { shipping: "Shipping", payment_fees: "Payment fees", fixed_costs: "Fixed monthly costs" } as const;
const fmt = (v: unknown, c: string | null) => money(v as number, c);
const PROFIT_DEF = { direction: "up", count: false, fmt, short: fmt } as unknown as MetricDef;

export const costsHref = (workspaceId: string) => workspaceHref(workspaceId, "settings", "&section=costs");

export function ProfitPanel({
  workspaceId,
  data,
  error,
  canEdit,
  onCostsSaved,
}: {
  workspaceId: string;
  data: StoreSales | null;
  error: string | null;
  canEdit: boolean;
  onCostsSaved: () => void;
}) {
  if (error)
    return (
      <Note tone="bad" icon={<IconAlert />} title="Couldn't load your profit">
        {error}
      </Note>
    );
  if (!data || data.stores.length === 0) return null;
  return (
    <>
      {data.currencies.map((cur) => (
        <section key={cur.currency} className="card profit" aria-label={`Estimated profit in ${cur.currency}`}>
          {cur.profit.status === "ok" ? (
            <Worked workspaceId={workspaceId} data={data} cur={cur} canEdit={canEdit} />
          ) : cur.profit.status === "needs_product_costs" ? (
            <NeedsCosts workspaceId={workspaceId} data={data} cur={cur} canEdit={canEdit} onSaved={onCostsSaved} />
          ) : (
            <Unavailable workspaceId={workspaceId} profit={cur.profit} />
          )}
        </section>
      ))}
    </>
  );
}

function Head({ children }: { children?: ReactNode }) {
  return (
    <div className="profit-head">
      <IconWallet size={18} />
      <h2>Estimated profit</h2>
      {children}
    </div>
  );
}

function Worked({ workspaceId, data, cur, canEdit }: { workspaceId: string; data: StoreSales; cur: StoreSalesCurrency; canEdit: boolean }) {
  const p = cur.profit;
  const c = cur.currency;
  const profit = p.estimated_profit!;
  const hasFixed = p.lines.some((l) => l.key === "fixed_costs");
  const before = p.lines.filter((l) => l.key !== "fixed_costs");
  const fixed = p.lines.find((l) => l.key === "fixed_costs");
  const off = (["shipping", "payment_fees", "fixed_costs"] as const).filter((k) => p.included[k]?.status === "no");
  const partial = (["shipping", "payment_fees", "fixed_costs"] as const).filter((k) => p.included[k]?.status === "partial");
  const shares = p.product_cost_shares;
  const uncovered = shares ? 1 - shares.shopify - shares.average_margin : 0;
  const row = (l: { key: ProfitLineKey; amount: number }) => (
    <div key={l.key} className="profit-line">
      <dt>{LINE_LABEL[l.key]}</dt>
      <dd>{money(l.amount, c)}</dd>
    </div>
  );
  return (
    <div className="profit-grid">
      <div className="profit-main">
        <Head>{p.rough && <Chip tone="warn">Rough estimate</Chip>}</Head>
        <span className="small muted">
          {fmtRange(data.period.start, data.period.end)}
          {data.currencies.length > 1 && ` · stores in ${c}`}
        </span>
        <strong className={`profit-value tabular ${profit < 0 ? "loss" : ""}`}>{money(profit, c)}</strong>
        <div className="row wrap small muted" style={{ gap: 8 }}>
          {p.not_comparable ? (
            <span>No comparison: {p.not_comparable.charAt(0).toLowerCase() + p.not_comparable.slice(1)}</span>
          ) : (
            <>
              <DeltaPill change={countChange(profit, p.previous_estimated_profit)} def={PROFIT_DEF} currency={c} />
              <span>vs {fmtRange(data.previous_period.start, data.previous_period.end)}</span>
            </>
          )}
        </div>
        {hasFixed && (
          <div className="profit-second">
            <span>
              <strong>Profit from orders</strong>
              <span className="small muted">Before fixed costs: what your products and ads make</span>
            </span>
            <strong className="tabular">{money(p.profit_from_orders, c)}</strong>
          </div>
        )}
        {p.rough && shares && (
          <p className="small muted">
            {pct(shares.average_margin, 0)} of product sales have no cost in Shopify, so your average margin is used for them.
          </p>
        )}
        {uncovered >= 0.005 && <p className="small muted">{pct(uncovered, 0)} of product sales have no cost yet, so profit is a little too high.</p>}
      </div>
      <div className="profit-how">
        <h3>How we got there</h3>
        <dl>
          {before.map(row)}
          {hasFixed && (
            <div className="profit-line sum">
              <dt>Profit from orders</dt>
              <dd>{money(p.profit_from_orders, c)}</dd>
            </div>
          )}
          {fixed && row(fixed)}
          <div className="profit-line sum total">
            <dt>Estimated profit</dt>
            <dd>{money(profit, c)}</dd>
          </div>
        </dl>
        <ul className="profit-off">
          {p.included.ad_spend?.status === "no" && <li>Ad spend not included: it is in another currency</li>}
          {partial.map((k) => (
            <li key={k}>
              {COST_LABEL[k]} included only from {fmtDay(p.included[k]!.since, true)}
            </li>
          ))}
          {off.map((k) => (
            <li key={k}>
              {COST_LABEL[k]} not included{" "}
              {canEdit && (
                <Link href={costsHref(workspaceId)} aria-label={`Add ${COST_LABEL[k].toLowerCase()}`}>
                  Add
                </Link>
              )}
            </li>
          ))}
          <li>
            Tax not included
            {canEdit && off.length < 3 && (
              <>
                {" · "}
                <Link href={costsHref(workspaceId)}>Edit your costs</Link>
              </>
            )}
          </li>
        </ul>
      </div>
    </div>
  );
}

function NeedsCosts({
  workspaceId,
  data,
  cur,
  canEdit,
  onSaved,
}: {
  workspaceId: string;
  data: StoreSales;
  cur: StoreSalesCurrency;
  canEdit: boolean;
  onSaved: () => void;
}) {
  const [margin, setMargin] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const shop = data.stores.find((s) => s.currency === cur.currency)?.shop_domain;
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const now = await api.costs(workspaceId);
      const keep = now.items.filter((i) => i.currency === cur.currency && i.kind !== "average_margin");
      await api.saveCosts(workspaceId, cur.currency, [...keep, { kind: "average_margin", start_date: null, amount: null, percent: Number(margin) }]);
      onSaved();
    } catch (err) {
      setError(handleError(err, "Could not save the margin.") ?? "Could not save the margin.");
    } finally {
      setBusy(false);
    }
  };
  const missing = cur.profit.products_without_cost;
  return (
    <div className="profit-grid">
      <div className="profit-main">
        <Head />
        <p className="profit-ask">Add product costs to see your profit</p>
        <p className="small ink-2">
          Only {pct(cur.totals.cost_coverage ?? 0, 0)} of your product sales have a cost in Shopify. Profit needs at least 90%.
        </p>
        {canEdit ? (
          <>
            {shop && (
              <a className="btn btn-primary" href={`https://${shop}/admin/products`} target="_blank" rel="noreferrer">
                Add costs in Shopify <IconExternal size={14} />
              </a>
            )}
            <p className="xsmall muted">Fill in &ldquo;Cost per item&rdquo; on each product. getmatics picks it up within a day.</p>
            <form onSubmit={save} className="profit-margin">
              <label htmlFor={`margin-${cur.currency}`}>Or use one average margin for now</label>
              <div className="row wrap" style={{ gap: 8 }}>
                <span className="input-unit">
                  <input id={`margin-${cur.currency}`} className="input" type="number" min="0" max="100" step="0.1" required placeholder="40" value={margin} onChange={(e) => setMargin(e.target.value)} />
                  <span>%</span>
                </span>
                <button className="btn btn-secondary" disabled={busy}>
                  {busy ? "Saving…" : "Show a rough estimate"}
                </button>
              </div>
              <span className="hint">With 40%, a $100 sale is counted as $60 of product cost.</span>
              {error && <span className="small" style={{ color: "var(--down)" }}>{error}</span>}
            </form>
          </>
        ) : (
          <p className="small muted">Ask someone who manages this workspace to add them.</p>
        )}
      </div>
      <div className="profit-how">
        <h3>Best sellers without a cost</h3>
        <dl>
          {missing.map((m) => (
            <div key={m.product} className="profit-line">
              <dt>{m.product}</dt>
              <dd>{money(m.net_sales, cur.currency)}</dd>
            </div>
          ))}
        </dl>
        <p className="xsmall muted">Net sales, {fmtRange(data.period.start, data.period.end)}</p>
      </div>
    </div>
  );
}

function Unavailable({ workspaceId, profit }: { workspaceId: string; profit: StoreProfit }) {
  const importing = profit.status === "importing";
  return (
    <div className="profit-main">
      <Head />
      <p className="profit-ask">{importing ? "Your orders are still importing" : "This period starts before your imported orders"}</p>
      <p className="small ink-2">
        <IconInfo size={13} style={{ verticalAlign: -2 }} />{" "}
        {importing
          ? "Profit appears here when the import finishes."
          : `Orders are imported from ${fmtDay(profit.store_history_from, true)}. Pick a later start date, or import more history.`}
      </p>
      {!importing && (
        <Link className="btn btn-secondary btn-sm" href={`${workspaceHref(workspaceId, "data")}#shopify`}>
          Open Integrations
        </Link>
      )}
    </div>
  );
}
