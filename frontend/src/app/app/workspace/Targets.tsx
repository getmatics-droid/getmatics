"use client";

/*
 * Business goals: the goal type decides which targets matter. Without targets, every
 * verdict is relative to the account's own average, and the page says so.
 * Only the fields of the chosen goal type are kept; the others are cleared on save.
 */

import { FormEvent, useEffect, useState } from "react";
import { api, Objective, PrimaryOutcome, Targets, TargetsIn } from "@/lib/api";
import { handleError } from "@/lib/session";
import { IconCheckCircle } from "@/components/icons";
import { Chip, Note } from "@/components/ui";

const num = (v: string) => (v.trim() === "" ? null : Number(v));
const str = (v: number | string | null | undefined) => (v === null || v === undefined ? "" : String(v));

export const GOAL_TYPES: { id: Objective; label: string; hint: string }[] = [
  { id: "sales", label: "Online sales", hint: "Purchases, ROAS and cost per conversion" },
  { id: "leads", label: "Leads or calls", hint: "Lead count and cost per lead" },
  { id: "traffic", label: "Website traffic", hint: "Clicks and cost per click" },
  { id: "awareness", label: "Awareness", hint: "Reach within a budget" },
];

type Field = {
  key: keyof TargetsIn;
  label: string;
  money?: boolean;
  step?: string;
  hint?: string;
};

const FIELDS: Record<Objective, Field[]> = {
  not_set: [],
  sales: [
    { key: "target_roas", label: "Target ROAS (4 = 4×)", step: "0.01", hint: "Google-reported conversion value ÷ spend" },
    { key: "target_cpa", label: "Target cost per conversion", money: true, step: "0.01" },
    { key: "monthly_conversions", label: "Conversions per month", step: "1" },
    { key: "monthly_conversion_value", label: "Conversion value per month", money: true, step: "1", hint: "As reported by Google Ads" },
    { key: "monthly_revenue", label: "Revenue per month", money: true, step: "1", hint: "Needs a store connection (Shopify, coming later)" },
  ],
  leads: [
    { key: "target_cpl", label: "Target cost per lead", money: true, step: "0.01", hint: "Counts only actions you map to leads, calls or forms" },
    { key: "monthly_leads", label: "Leads per month", step: "1" },
  ],
  traffic: [
    { key: "monthly_clicks", label: "Clicks per month", step: "1" },
    { key: "target_cpc", label: "Target cost per click", money: true, step: "0.01" },
  ],
  awareness: [],
};
const ALL_GOAL_KEYS = [...new Set(Object.values(FIELDS).flat().map((f) => f.key))];

export function TargetsCard({ workspaceId, currency, onSaved }: { workspaceId: string; currency: string | null; onSaved: (t: Targets) => void }) {
  const [t, setT] = useState<Targets | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ tone: "good" | "bad"; text: string } | null>(null);

  useEffect(() => {
    api
      .targets(workspaceId)
      .then((d) => {
        setT(d);
        const f: Record<string, string> = {
          objective: d.objective,
          primary_outcome: d.primary_outcome ?? "",
          monthly_budget: str(d.monthly_budget),
          growth_pct: str(d.growth_pct),
          min_conversions: d.min_conversions.toString(),
          currency: d.currency ?? currency ?? "",
        };
        for (const k of ALL_GOAL_KEYS) f[k] = str(d[k] as number | null);
        setForm(f);
      })
      .catch((err) => setMsg({ tone: "bad", text: handleError(err, "Could not load goals.") ?? "Could not load goals." }));
  }, [workspaceId, currency]);

  if (!t) return msg ? <Note tone="bad" title="Goals">{msg.text}</Note> : null;
  const objective = form.objective as Objective;
  const set = (k: string) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    const visible = new Set(FIELDS[objective].map((f) => f.key));
    const body: TargetsIn = {
      objective,
      currency: form.currency ? form.currency.toUpperCase() : null,
      monthly_budget: num(form.monthly_budget),
      min_conversions: Number(form.min_conversions) || 15,
      growth_pct: objective === "not_set" || objective === "awareness" ? null : num(form.growth_pct),
      primary_outcome: objective === "leads" ? ((form.primary_outcome || "lead") as PrimaryOutcome) : objective === "sales" ? "purchase" : null,
      target_roas: null,
      target_cpa: null,
    };
    for (const k of ALL_GOAL_KEYS) (body as unknown as Record<string, number | null>)[k] = visible.has(k) ? num(form[k] ?? "") : null;
    try {
      const saved = await api.saveTargets(workspaceId, body);
      setT(saved);
      setMsg({ tone: "good", text: "Saved. Insights and the Overview now use these goals." });
      onSaved(saved);
    } catch (err) {
      setMsg({ tone: "bad", text: handleError(err, "Could not save goals.") ?? "Could not save goals." });
    } finally {
      setBusy(false);
    }
  };
  const off = !t.can_edit || busy;
  const cur = form.currency || "currency";
  const input = (f: Field) => (
    <div className="field" key={f.key}>
      <label htmlFor={`t-${f.key}`}>
        {f.label}
        {f.money ? ` (${cur})` : ""}
      </label>
      <input id={`t-${f.key}`} className="input" type="number" min="0" step={f.step} value={form[f.key] ?? ""} onChange={set(f.key)} disabled={off} placeholder="Not set" />
      {f.hint && <span className="hint">{f.hint}</span>}
    </div>
  );
  return (
    <form onSubmit={save} className="stack" style={{ gap: 16 }}>
      <div className="type-cards goal-types" role="group" aria-label="Goal type">
        {GOAL_TYPES.map((g) => (
          <button
            key={g.id}
            type="button"
            className="type-card"
            aria-pressed={objective === g.id}
            disabled={off}
            onClick={() => setForm({ ...form, objective: objective === g.id ? "not_set" : g.id })}
          >
            <strong>{g.label}</strong>
            <span className="small muted">{g.hint}</span>
          </button>
        ))}
      </div>
      {objective === "not_set" && <p className="xsmall muted">No goal yet: insights compare campaigns with the account average.</p>}

      <div className="targets-grid">
        {objective === "leads" && (
          <div className="field">
            <label htmlFor="t-outcome">What counts as a lead</label>
            <select id="t-outcome" className="input" value={form.primary_outcome || "lead"} onChange={set("primary_outcome")} disabled={off}>
              {(["lead", "call", "form", "signup"] as PrimaryOutcome[]).map((k) => (
                <option key={k} value={k}>
                  {t.primary_outcomes[k]}
                </option>
              ))}
            </select>
          </div>
        )}
        {FIELDS[objective].map(input)}
        {objective !== "not_set" && objective !== "awareness" && (
          <div className="field">
            <label htmlFor="t-growth">Growth vs last month (%)</label>
            <input id="t-growth" className="input" type="number" min="-100" max="1000" step="1" value={form.growth_pct} onChange={set("growth_pct")} disabled={off} placeholder="Not set" />
            <span className="hint">In {objective === "leads" ? "leads" : objective === "traffic" ? "conversions" : "purchases"}, same days of the month</span>
          </div>
        )}
        <div className="field">
          <label htmlFor="t-budget">Monthly ad budget ({cur})</label>
          <input id="t-budget" className="input" type="number" min="0" step="1" value={form.monthly_budget} onChange={set("monthly_budget")} disabled={off} placeholder="Not set" />
        </div>
      </div>

      <details className="disclose">
        <summary>Currency and sample size</summary>
        <div className="targets-grid" style={{ marginTop: 10 }}>
          <div className="field">
            <label htmlFor="t-currency">Currency of money targets</label>
            <input id="t-currency" className="input" value={form.currency} maxLength={3} onChange={set("currency")} disabled={off} placeholder="USD" />
            <span className="hint">Money targets apply only to figures in this currency</span>
          </div>
          <div className="field">
            <label htmlFor="t-min">Conversions needed for a firm conclusion</label>
            <input id="t-min" className="input" type="number" min="1" max="1000" value={form.min_conversions} onChange={set("min_conversions")} disabled={off} />
          </div>
        </div>
      </details>

      <div className="row wrap" style={{ gap: 10 }}>
        {t.can_edit ? (
          <button className="btn btn-primary btn-sm" disabled={busy}>
            {busy ? "Saving…" : "Save goals"}
          </button>
        ) : (
          <Chip tone="neutral">Only owners, admins and managers can change goals</Chip>
        )}
        {msg && (
          <span className={`small ${msg.tone === "bad" ? "" : "ink-2"}`} style={msg.tone === "bad" ? { color: "var(--down)" } : undefined}>
            {msg.tone === "good" && <IconCheckCircle size={14} />} {msg.text}
          </span>
        )}
      </div>
    </form>
  );
}
