"use client";

/*
 * Targets: what insights judge campaigns against. Without them, every verdict is
 * relative to the account's own average, and the page says so.
 */

import { FormEvent, useEffect, useState } from "react";
import { api, Objective, Targets, TargetsIn } from "@/lib/api";
import { handleError } from "@/lib/session";
import { IconCheckCircle } from "@/components/icons";
import { Chip, Note } from "@/components/ui";

const num = (v: string) => (v.trim() === "" ? null : Number(v));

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
        setForm({
          objective: d.objective,
          target_roas: d.target_roas?.toString() ?? "",
          target_cpa: d.target_cpa?.toString() ?? "",
          monthly_budget: d.monthly_budget?.toString() ?? "",
          min_conversions: d.min_conversions.toString(),
          currency: d.currency ?? currency ?? "",
        });
      })
      .catch((err) => setMsg({ tone: "bad", text: handleError(err, "Could not load targets.") ?? "Could not load targets." }));
  }, [workspaceId, currency]);

  if (!t) return msg ? <Note tone="bad" title="Targets">{msg.text}</Note> : null;
  const set = (k: string) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    const body: TargetsIn = {
      objective: form.objective as Objective,
      target_roas: num(form.target_roas),
      target_cpa: num(form.target_cpa),
      monthly_budget: num(form.monthly_budget),
      min_conversions: Number(form.min_conversions) || 15,
      currency: form.currency ? form.currency.toUpperCase() : null,
    };
    try {
      const saved = await api.saveTargets(workspaceId, body);
      setT(saved);
      setMsg({ tone: "good", text: "Saved. Insights now use these targets." });
      onSaved(saved);
    } catch (err) {
      setMsg({ tone: "bad", text: handleError(err, "Could not save targets.") ?? "Could not save targets." });
    } finally {
      setBusy(false);
    }
  };
  const off = !t.can_edit || busy;
  const cur = form.currency || "currency";
  return (
    <form onSubmit={save} className="stack" style={{ gap: 12 }}>
      <p className="xsmall muted">
        {t.is_set ? "Insights judge campaigns against these targets." : "No targets yet: insights compare campaigns with the account average."} Targets are for this workspace; money targets apply only to figures in their currency.
      </p>
      <div className="targets-grid">
        <div className="field">
          <label htmlFor="t-objective">Primary objective</label>
          <select id="t-objective" className="input" value={form.objective} onChange={set("objective")} disabled={off}>
            {Object.entries(t.objectives).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="t-roas">Target ROAS (e.g. 4 = 4x)</label>
          <input id="t-roas" className="input" type="number" min="0" step="0.01" value={form.target_roas} onChange={set("target_roas")} disabled={off} placeholder="Not set" />
        </div>
        <div className="field">
          <label htmlFor="t-cpa">Target cost per conversion or lead ({cur})</label>
          <input id="t-cpa" className="input" type="number" min="0" step="0.01" value={form.target_cpa} onChange={set("target_cpa")} disabled={off} placeholder="Not set" />
        </div>
        <div className="field">
          <label htmlFor="t-budget">Monthly ad budget ({cur})</label>
          <input id="t-budget" className="input" type="number" min="0" step="1" value={form.monthly_budget} onChange={set("monthly_budget")} disabled={off} placeholder="Not set" />
        </div>
        <div className="field">
          <label htmlFor="t-currency">Currency of these targets</label>
          <input id="t-currency" className="input" value={form.currency} maxLength={3} onChange={set("currency")} disabled={off} placeholder="USD" />
        </div>
        <div className="field">
          <label htmlFor="t-min">Conversions needed for a firm conclusion</label>
          <input id="t-min" className="input" type="number" min="1" max="1000" value={form.min_conversions} onChange={set("min_conversions")} disabled={off} />
        </div>
      </div>
      <div className="row wrap" style={{ gap: 10 }}>
        {t.can_edit ? (
          <button className="btn btn-primary btn-sm" disabled={busy}>
            {busy ? "Saving…" : "Save targets"}
          </button>
        ) : (
          <Chip tone="neutral">Only owners and admins can change targets</Chip>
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
