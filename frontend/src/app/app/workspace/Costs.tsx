"use client";

/*
 * Settings > Your costs: what estimated profit takes off besides product cost and ad
 * spend. Each cost can have several prices, each from its own date, so a new price does
 * not change earlier profit. Blank = not included; 0 = included and free.
 */

import { FormEvent, useEffect, useState } from "react";
import { api, BusinessCosts, CostEntry, CostKind } from "@/lib/api";
import { iso } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconCheckCircle, IconClose } from "@/components/icons";
import { Chip, Note } from "@/components/ui";

type Row = { id: number; kind: CostKind; start: string; dated: boolean; amount: string; percent: string };

const COSTS: { kind: CostKind; title: string; hint: string; percent?: string; amount?: string; percentHint?: string; amountHint?: string }[] = [
  {
    kind: "payment_fee",
    title: "Payment fees",
    hint: "The average across all your orders, taken from what customers pay for products and shipping.",
    percent: "Percentage",
    amount: "Plus, per order",
    percentHint: "2.9",
    amountHint: "0.30",
  },
  { kind: "shipping", title: "Shipping", hint: "What you pay the courier per order, on average. The shipping your customers pay is then added as income.", amount: "Per order", amountHint: "8" },
  { kind: "fixed_monthly", title: "Fixed monthly costs", hint: "One total for apps, salaries, rent and so on. It is spread over the days of the month.", amount: "Per month", amountHint: "1200" },
  { kind: "average_margin", title: "Average margin", hint: "Used only for products without a “Cost per item” in Shopify. Profit is marked as a rough estimate when many products need it.", percent: "Margin", percentHint: "40" },
];

let nextId = 1;
const str = (v: number | null) => (v === null || v === undefined ? "" : String(Number(v)));
const blank = (kind: CostKind, dated = false): Row => ({ id: nextId++, kind, start: dated ? iso(new Date()) : "", dated, amount: "", percent: "" });

function toRows(data: BusinessCosts, currency: string): Row[] {
  return COSTS.flatMap(({ kind }) => {
    const rows = data.items
      .filter((i) => i.currency === currency && i.kind === kind)
      .map((i) => ({ id: nextId++, kind, start: i.start_date ?? "", dated: i.start_date !== null, amount: str(i.amount), percent: str(i.percent) }));
    return rows.length ? rows : [blank(kind)];
  });
}

export function CostsCard({ workspaceId, fallbackCurrency }: { workspaceId: string; fallbackCurrency: string | null }) {
  const [data, setData] = useState<BusinessCosts | null>(null);
  const [currency, setCurrency] = useState("");
  const [rows, setRows] = useState<Row[]>([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    api
      .costs(workspaceId)
      .then((d) => {
        const c = d.store_currencies[0] ?? d.items[0]?.currency ?? fallbackCurrency ?? "USD";
        setData(d);
        setCurrency(c);
        setRows(toRows(d, c));
      })
      .catch((err) => setMsg({ ok: false, text: handleError(err, "Could not load your costs.") ?? "Could not load your costs." }));
  }, [workspaceId, fallbackCurrency]);

  if (!data) return msg ? <Note tone="bad" title="Your costs">{msg.text}</Note> : <p className="small muted">Loading…</p>;
  const off = !data.can_edit || busy;
  const change = (id: number, patch: Partial<Row>) => {
    setMsg(null);
    setRows(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));
  };
  const remove = (r: Row) => {
    setMsg(null);
    const rest = rows.filter((x) => x.id !== r.id);
    setRows(rest.some((x) => x.kind === r.kind) ? rest : [...rest, blank(r.kind)]);
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    const num = (v: string) => (v.trim() === "" ? null : Number(v));
    const items: CostEntry[] = rows
      .filter((r) => r.amount.trim() !== "" || r.percent.trim() !== "")
      .map((r) => ({ kind: r.kind, start_date: r.dated ? r.start : null, amount: num(r.amount), percent: num(r.percent) }));
    try {
      const saved = await api.saveCosts(workspaceId, currency, items);
      setData(saved);
      setRows(toRows(saved, currency));
      setMsg({ ok: true, text: "Saved. Profit now uses these costs everywhere." });
    } catch (err) {
      setMsg({ ok: false, text: handleError(err, "Could not save your costs.") ?? "Could not save your costs." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={save} className="costs">
      {data.store_currencies.length === 0 && (
        <Note tone="neutral" title="Profit needs a Shopify store">
          You can enter costs now; they are used once a store is connected.
        </Note>
      )}
      {data.store_currencies.length > 1 && (
        <div className="field" style={{ maxWidth: 220 }}>
          <label htmlFor="cost-currency">For stores in</label>
          <select
            id="cost-currency"
            className="input"
            value={currency}
            disabled={busy}
            onChange={(e) => {
              setCurrency(e.target.value);
              setRows(toRows(data, e.target.value));
              setMsg(null);
            }}
          >
            {data.store_currencies.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </select>
          <span className="hint">Save before you switch.</span>
        </div>
      )}
      {COSTS.map((c) => {
        const mine = rows.filter((r) => r.kind === c.kind);
        const entered = mine.some((r) => r.amount !== "" || r.percent !== "");
        return (
          <fieldset key={c.kind} className="cost">
            <legend>{c.title}</legend>
            <p className="small muted">{c.hint}</p>
            {mine.map((r) => (
              <div key={r.id} className="cost-row">
                {c.percent && (
                  <div className="field">
                    <label htmlFor={`p-${r.id}`}>{c.percent}</label>
                    <span className="input-unit">
                      <input id={`p-${r.id}`} className="input" type="number" min="0" max="100" step="0.001" placeholder={`e.g. ${c.percentHint}`} value={r.percent} disabled={off} onChange={(e) => change(r.id, { percent: e.target.value })} />
                      <span>%</span>
                    </span>
                  </div>
                )}
                {c.amount && (
                  <div className="field">
                    <label htmlFor={`a-${r.id}`}>{c.amount}</label>
                    <span className="input-unit">
                      <input id={`a-${r.id}`} className="input" type="number" min="0" step="0.01" placeholder={`e.g. ${c.amountHint}`} value={r.amount} disabled={off} onChange={(e) => change(r.id, { amount: e.target.value })} />
                      <span>{currency}</span>
                    </span>
                  </div>
                )}
                {r.dated ? (
                  <div className="field">
                    <label htmlFor={`d-${r.id}`}>From</label>
                    <input id={`d-${r.id}`} className="input" type="date" required value={r.start} disabled={off} onChange={(e) => change(r.id, { start: e.target.value })} />
                  </div>
                ) : (
                  mine.length > 1 && <span className="cost-from small muted">From the beginning</span>
                )}
                {mine.length > 1 && data.can_edit && (
                  <button type="button" className="btn btn-ghost btn-sm cost-remove" disabled={busy} onClick={() => remove(r)} aria-label={`Remove this price for ${c.title.toLowerCase()}`}>
                    <IconClose size={14} /> Remove
                  </button>
                )}
              </div>
            ))}
            {entered && data.can_edit && (
              <button
                type="button"
                className="btn btn-ghost btn-sm cost-add"
                disabled={busy}
                onClick={() => {
                  setMsg(null);
                  setRows([...rows, blank(c.kind, true)]);
                }}
              >
                It changed? Add a new {c.kind === "average_margin" ? "margin" : "price"} from a date
              </button>
            )}
          </fieldset>
        );
      })}
      <div className="row wrap" style={{ gap: 10 }}>
        {data.can_edit ? (
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Saving…" : "Save costs"}
          </button>
        ) : (
          <Chip tone="neutral">Only owners, admins and managers can change costs</Chip>
        )}
        <span role="status" className="small" style={msg && !msg.ok ? { color: "var(--down)" } : undefined}>
          {msg?.ok && <IconCheckCircle size={14} />} {msg?.text}
        </span>
      </div>
    </form>
  );
}
