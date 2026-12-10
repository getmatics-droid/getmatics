"use client";

/*
 * Goal progress (month to date, with a projection to month end) and the mapping of
 * Google Ads conversion actions to business outcomes. A line without the data it
 * needs says why; it never shows zero.
 */

import { useEffect, useState } from "react";
import Link from "next/link";
import { api, ConversionOutcomes, GoalLine, GoalProgress, GoalState, Outcome } from "@/lib/api";
import { fmtDay, money, num } from "@/lib/format";
import { handleError } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { IconCheckCircle } from "@/components/icons";
import { Chip, Note, Skeleton, Tone } from "@/components/ui";

const STATE: Record<GoalState, [string, Tone]> = {
  on_track: ["On track", "good"],
  at_risk: ["At risk", "warn"],
  off_track: ["Off track", "bad"],
  unavailable: ["Unavailable", "neutral"],
  no_data: ["No data yet", "neutral"],
};

function fmt(line: GoalLine, v: number | null, currency: string | null): string {
  if (v === null) return "—";
  if (line.unit === "money") return money(v, currency);
  if (line.unit === "ratio") return `${v.toFixed(2)}×`;
  if (line.unit === "pct") return `${v > 0 ? "+" : ""}${v.toFixed(1)}%`;
  return num(v, v < 100 ? 1 : 0);
}

function GoalRow({ line, currency, compact }: { line: GoalLine; currency: string | null; compact?: boolean }) {
  const [label, tone] = STATE[line.state];
  const shown = line.projected ?? line.actual;
  const fill = shown !== null && line.target > 0 && line.unit !== "pct" ? Math.min(100, (line.higher_is_better ? shown / line.target : line.target / Math.max(shown, 1e-9)) * 100) : null;
  const muted = line.state === "unavailable" || line.state === "no_data";
  return (
    <div className={`goal-row ${muted ? "muted-row" : ""} ${compact ? "compact" : ""}`}>
      <div className="goal-main">
        <span className="small goal-label">
          {line.label}
          {compact && (
            <Chip tone={tone} dot={!muted}>
              {label}
            </Chip>
          )}
        </span>
        {muted ? (
          <span className="xsmall muted">{line.reason}</span>
        ) : (
          <span className="xsmall ink-2 tabular">
            {line.projected !== null ? (
              <>
                {fmt(line, line.actual, currency)} so far · on pace for <strong>{fmt(line, line.projected, currency)}</strong>
              </>
            ) : (
              <strong>{fmt(line, line.actual, currency)}</strong>
            )}{" "}
            · goal {fmt(line, line.target, currency)}
          </span>
        )}
        {fill !== null && !muted && (
          <div className={`goal-meter ${tone}`} aria-hidden>
            <div style={{ width: `${fill}%` }} />
          </div>
        )}
      </div>
      {!compact && (
        <Chip tone={tone} dot={!muted}>
          {label}
        </Chip>
      )}
    </div>
  );
}

/** Month-to-date progress against every goal that is set. */
export function GoalProgressCard({ workspaceId, compact, canEdit }: { workspaceId: string; compact?: boolean; canEdit: boolean }) {
  const [p, setP] = useState<GoalProgress | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .goalProgress(workspaceId)
      .then(setP)
      .catch((err) => setError(handleError(err, "Could not load goal progress.") ?? "Could not load goal progress."));
  }, [workspaceId]);

  if (error) return compact ? null : <Note tone="bad" title="Goals">{error}</Note>;
  if (!p)
    return (
      <section className="card card-pad stack" style={{ gap: 10 }}>
        <Skeleton h={18} w={160} />
        <Skeleton h={40} />
        <Skeleton h={40} />
      </section>
    );
  if (p.lines.length === 0) {
    if (compact) return null;
    return (
      <section className="card card-pad">
        <p className="small muted" style={{ margin: 0 }}>
          No goal targets yet. Pick a goal type and add one or two targets below to see month-to-date progress here and on the Overview.
        </p>
      </section>
    );
  }
  const off = p.lines.filter((l) => l.state === "off_track").length;
  // The Overview stays calm: lines without data are listed in Settings only.
  const shown = compact ? p.lines.filter((l) => l.state !== "unavailable" && l.state !== "no_data") : p.lines;
  const hidden = p.lines.length - shown.length;
  return (
    <section className="card">
      <div className="card-head">
        <h2>
          Goals{" "}
          <span className="muted" style={{ fontWeight: 400 }}>
            {p.period ? `· ${fmtDay(p.period.start)} – ${fmtDay(p.period.end)}` : ""}
          </span>
        </h2>
        {compact ? (
          <Link className="xsmall" href={workspaceHref(workspaceId, "settings")}>
            {canEdit ? "Edit goals" : "See goals"}
          </Link>
        ) : (
          <span className="xsmall muted">{off ? `${off} off track` : "Month to date"}</span>
        )}
      </div>
      <div className="goal-list">
        {shown.map((l) => (
          <GoalRow key={l.key} line={l} currency={p.currency} compact={compact} />
        ))}
      </div>
      {compact && hidden > 0 && (
        <div className="card-foot">
          <span className="xsmall muted">
            {hidden} {hidden === 1 ? "goal needs" : "goals need"} data not connected yet
          </span>
        </div>
      )}
    </section>
  );
}

/** What each Google Ads conversion action means for the business. */
export function ConversionMapping({ workspaceId, onSaved }: { workspaceId: string; onSaved?: () => void }) {
  const [d, setD] = useState<ConversionOutcomes | null>(null);
  const [choice, setChoice] = useState<Record<string, Outcome>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const key = (a: { account: string; conversion_action_id: string }) => `${a.account}/${a.conversion_action_id}`;

  useEffect(() => {
    api
      .conversionOutcomes(workspaceId)
      .then((r) => {
        setD(r);
        setChoice(Object.fromEntries(r.actions.map((a) => [key(a), a.outcome])));
      })
      .catch((err) => setMsg({ ok: false, text: handleError(err, "Could not load conversion actions.") ?? "Could not load conversion actions." }));
  }, [workspaceId]);

  if (!d) return msg ? <Note tone="bad" title="Conversion actions">{msg.text}</Note> : <Skeleton h={120} />;
  if (d.actions.length === 0) return <p className="small muted">No conversion actions imported yet. They appear after the first import.</p>;
  const unsaved = d.actions.some((a) => !a.saved || choice[key(a)] !== a.outcome);
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await api.saveConversionOutcomes(
        workspaceId,
        d.actions.map((a) => ({ account: a.account, conversion_action_id: Number(a.conversion_action_id), outcome: choice[key(a)] })),
      );
      setD(r);
      setMsg({ ok: true, text: "Saved. Lead figures now use this mapping." });
      onSaved?.();
    } catch (err) {
      setMsg({ ok: false, text: handleError(err) ?? "Could not save." });
    } finally {
      setBusy(false);
    }
  };
  const multi = new Set(d.actions.map((a) => a.account)).size > 1;
  return (
    <div className="stack" style={{ gap: 12 }}>
      {!d.mapped && (
        <p className="xsmall muted" style={{ margin: 0 }}>
          Suggested from Google&apos;s categories. Check them and save: until then, cost per lead and lead counts stay unavailable.
        </p>
      )}
      <div className="table-wrap scroll">
        <table className="data">
          <thead>
            <tr>
              <th>Conversion action</th>
              <th className="num">Conv. (last 30 days)</th>
              <th>Counts as</th>
            </tr>
          </thead>
          <tbody>
            {d.actions.map((a) => (
              <tr key={key(a)}>
                <td>
                  <span style={{ display: "block" }}>{a.name ?? a.conversion_action_id}</span>
                  <span className="xsmall muted">
                    {[multi ? a.account_name ?? a.account : null, a.counted_in_conversions === false ? "not in Conversions column" : null, a.status && a.status !== "ENABLED" ? a.status.toLowerCase() : null]
                      .filter(Boolean)
                      .join(" · ") || (a.google_category ?? "").toLowerCase().replaceAll("_", " ")}
                  </span>
                </td>
                <td className="num tabular">{num(a.conversions, 1)}</td>
                <td>
                  <select
                    className="input input-sm"
                    aria-label={`Outcome for ${a.name}`}
                    value={choice[key(a)]}
                    disabled={!d.can_edit || busy}
                    onChange={(e) => setChoice({ ...choice, [key(a)]: e.target.value as Outcome })}
                  >
                    {Object.entries(d.outcomes).map(([k, v]) => (
                      <option key={k} value={k}>
                        {v}
                      </option>
                    ))}
                  </select>
                  {!a.saved && <span className="xsmall muted" style={{ marginLeft: 8 }}>suggested</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row wrap" style={{ gap: 10 }}>
        {d.can_edit && (
          <button className="btn btn-primary btn-sm" disabled={busy || !unsaved} onClick={save}>
            {busy ? "Saving…" : d.mapped ? "Save mapping" : "Confirm mapping"}
          </button>
        )}
        {msg && (
          <span className="small" style={msg.ok ? undefined : { color: "var(--down)" }}>
            {msg.ok && <IconCheckCircle size={14} />} {msg.text}
          </span>
        )}
      </div>
    </div>
  );
}
