"use client";

/*
 * Agency overview: one row per client workspace with status, freshness, spend this
 * month, the KPI that fits the client's goal, goal progress and open alerts.
 * Money is never added across currencies, and KPIs of different goals are never
 * compared: each row speaks for its own client. Missing figures show as "—" with a
 * reason, never as zero.
 */

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { AgencyOverview as Overview, api, ClientRow, GoalState, Insights, Objective, Organization, Workspace } from "@/lib/api";
import { ago, fmtDay, money } from "@/lib/format";
import { handleError } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { presetRange } from "@/components/RangePicker";
import { Chip, initials, Segmented, Tone } from "@/components/ui";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";

const STALE_AFTER_MS = 30 * 3600 * 1000;

const OBJECTIVE: Record<Objective, string> = {
  sales: "Online sales",
  leads: "Leads or calls",
  traffic: "Website traffic",
  awareness: "Awareness",
  not_set: "No goal set",
};

const GOAL_TONE: Record<GoalState, Tone> = { on_track: "good", at_risk: "warn", off_track: "bad", unavailable: "neutral", no_data: "neutral" };
const GOAL_WORD: Record<GoalState, string> = { on_track: "on track", at_risk: "at risk", off_track: "off track", unavailable: "unavailable", no_data: "no data" };

type Alerts = { critical: number; warning: number } | "error" | undefined;

/** One status per client, worst first. */
function clientStatus(r: ClientRow): [string, Tone] {
  if (r.plan?.name === "locked") return ["Needs Pro", "neutral"];
  if (r.connection === "needs_reconnect") return ["Reconnect needed", "bad"];
  if (r.connection === "error") return ["Connection error", "bad"];
  if (r.connection === "not_connected" || r.connection === "disconnected") return ["Not connected", "neutral"];
  if (r.accounts === 0) return ["No accounts chosen", "neutral"];
  if (r.importing) return ["Importing", "busy"];
  if (!r.last_synced_at || Date.now() - new Date(r.last_synced_at).getTime() > STALE_AFTER_MS) return ["Out of date", "warn"];
  return ["Up to date", "good"];
}

function needsAttention(r: ClientRow, a: Alerts): boolean {
  const [, tone] = clientStatus(r);
  return tone === "bad" || tone === "warn" || r.goals.off_track > 0 || (typeof a === "object" && a.critical > 0);
}

function kpiValue(r: ClientRow): string {
  const k = r.kpi;
  if (!k || k.value === null) return "—";
  return k.unit === "ratio" ? `${k.value.toFixed(2)}×` : money(k.value, r.currency);
}

function kpiTarget(r: ClientRow): string | null {
  const k = r.kpi;
  if (!k || k.target === null) return null;
  return k.unit === "ratio" ? `${k.target.toFixed(2)}×` : money(k.target, r.currency);
}

/** Loads open alerts for each client a few at a time, so the table appears at once. */
function useAlerts(rows: ClientRow[] | undefined): Record<string, Alerts> {
  const [alerts, setAlerts] = useState<Record<string, Alerts>>({});
  useEffect(() => {
    if (!rows) return;
    let cancelled = false;
    const queue = rows.filter((r) => r.accounts > 0 && r.plan?.name !== "locked").map((r) => r.id);
    const worker = async () => {
      for (let id = queue.shift(); id && !cancelled; id = queue.shift()) {
        try {
          const { start, end } = presetRange("last30");
          const ins = await api.metrics<Insights>(id, "insights", { start, end });
          const count = (s: string) => ins.alerts.filter((a) => a.severity === s).length;
          if (!cancelled) setAlerts((p) => ({ ...p, [id]: { critical: count("critical"), warning: count("warning") } }));
        } catch {
          if (!cancelled) setAlerts((p) => ({ ...p, [id]: "error" }));
        }
      }
    };
    void Promise.all([worker(), worker(), worker()]);
    return () => {
      cancelled = true;
    };
  }, [rows]);
  return alerts;
}

function ArchivedClients({ org, onRestored }: { org: Organization; onRestored: () => void }) {
  const [items, setItems] = useState<Workspace[] | null>(null);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  useEffect(() => {
    api
      .archivedWorkspaces(org.id)
      .then(setItems)
      .catch(() => setItems([]));
  }, [org.id]);
  if (!items || items.length === 0) return null;
  return (
    <div className="stack" style={{ gap: 8 }}>
      <button className="btn btn-ghost btn-sm" style={{ alignSelf: "flex-start", justifySelf: "start" }} onClick={() => setOpen(!open)} aria-expanded={open}>
        {open ? "Hide" : "Show"} archived ({items.length})
      </button>
      {open && (
        <div className="card">
          {items.map((w) => (
            <div key={w.id} className="spread card-pad" style={{ borderTop: "1px solid var(--line)", paddingTop: 12, paddingBottom: 12 }}>
              <span>
                <strong>{w.name}</strong>
                <span className="small muted"> · archived {w.archived_at ? fmtDay(w.archived_at.slice(0, 10), true) : ""} · data kept, not syncing</span>
              </span>
              <button
                className="btn btn-secondary btn-sm"
                disabled={busy !== null}
                onClick={async () => {
                  setBusy(w.id);
                  try {
                    await api.restoreWorkspace(w.id);
                    setItems(items.filter((x) => x.id !== w.id));
                    onRestored();
                  } finally {
                    setBusy(null);
                  }
                }}
              >
                Restore
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function RowActions({ row, canManage, onArchived }: { row: ClientRow; canManage: boolean; onArchived: () => void }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (confirm) {
    return (
      <span className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
        <span className="small" title="Data is kept. Syncing stops and AI apps lose access until you restore it.">
          Archive?
        </span>
        <button
          className="btn btn-secondary btn-sm"
          disabled={busy}
          onClick={async () => {
            setBusy(true);
            try {
              await api.archiveWorkspace(row.id);
              onArchived();
            } catch (err) {
              setError(handleError(err));
              setBusy(false);
            }
          }}
        >
          Yes, archive
        </button>
        <button className="btn btn-ghost btn-sm" onClick={() => setConfirm(false)}>
          Cancel
        </button>
        {error && <span className="error-text">{error}</span>}
      </span>
    );
  }
  return (
    <span className="row" style={{ gap: 2, justifyContent: "flex-end" }}>
      {row.role && ["owner", "admin", "manager", "analyst"].includes(row.role) && row.plan?.full !== false && (
        <Link className="btn btn-ghost btn-sm" href={`/app/report/?id=${row.id}`} title={`Monthly report for ${row.name}`}>
          Report
        </Link>
      )}
      <Link className="btn btn-ghost btn-sm" href={workspaceHref(row.id, "settings", "&section=team")}>
        Team
      </Link>
      {canManage && (
        <button className="btn btn-ghost btn-sm" onClick={() => setConfirm(true)}>
          Archive
        </button>
      )}
    </span>
  );
}

export function AgencyOverview({ org, addClient }: { org: Organization; addClient: React.ReactNode }) {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const [filter, setFilter] = useState<"all" | "attention">("all");
  const alerts = useAlerts(data?.clients);

  useEffect(() => {
    setError(null);
    api
      .overview(org.id)
      .then(setData)
      .catch((err) => setError(handleError(err, "Could not load the overview.")));
  }, [org.id, reload]);

  const rows = useMemo(() => {
    const all = data?.clients ?? [];
    return filter === "all" ? all : all.filter((r) => needsAttention(r, alerts[r.id]));
  }, [data, filter, alerts]);
  const attention = (data?.clients ?? []).filter((r) => needsAttention(r, alerts[r.id])).length;
  const canManage = data?.organization.can_manage ?? false;
  const word = org.account_type === "agency" ? "client" : "workspace";

  if (error) return <ErrorState title="Could not load the overview" message={error} onRetry={() => setReload((n) => n + 1)} />;
  if (!data) return <LoadingState variant="table" rows={4} label="Loading clients" />;

  return (
    <div className="stack" style={{ gap: 14 }}>
      <div className="card card-pad agency-summary">
        <div>
          <div className="xsmall muted">{org.account_type === "agency" ? "Clients" : "Workspaces"}</div>
          <div className="agency-figure">{data.clients.length}</div>
        </div>
        <div>
          <div className="xsmall muted">Need attention</div>
          <div className="agency-figure" style={{ color: attention ? "var(--warn-ink)" : undefined }}>
            {attention}
          </div>
        </div>
        <div className="grow">
          <div className="xsmall muted" title="Each currency is totalled on its own; currencies are never converted or added together.">
            Spend this month, by currency
          </div>
          <div className="row wrap" style={{ gap: 16 }}>
            {data.spend_by_currency.length === 0 && <span className="agency-figure muted">—</span>}
            {data.spend_by_currency.map((t) => (
              <span key={t.currency}>
                <span className="agency-figure">{money(t.spend, t.currency, { compact: true })}</span>
                <span className="small muted">
                  {" "}
                  {t.currency} · {t.clients} {word}
                  {t.clients === 1 ? "" : "s"}
                </span>
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="spread" style={{ flexWrap: "wrap" }}>
        <Segmented
          label="Show"
          value={filter}
          options={[
            { value: "all", label: `All ${word}s` },
            { value: "attention", label: `Needs attention${attention ? ` (${attention})` : ""}` },
          ]}
          onChange={setFilter}
        />
        {addClient}
      </div>

      <section className="card" style={{ overflow: "hidden" }}>
        {rows.length === 0 ? (
          <EmptyState title={filter === "attention" ? "Nothing needs attention" : `No ${word}s yet`}>
            {filter === "attention" ? `Every ${word} is up to date, with no goal off track and no critical alert.` : `Add a ${word} to start.`}
          </EmptyState>
        ) : (
          <div className="table-wrap scroll">
            <table className="data agency-table">
              <thead>
                <tr>
                  <th>{org.account_type === "agency" ? "Client" : "Workspace"}</th>
                  <th>Status</th>
                  <th className="num">Spend this month</th>
                  <th className="num" title="The figure that fits each client's goal, this month so far. Not comparable across goals.">
                    Key result
                  </th>
                  <th>Goals</th>
                  <th>Alerts</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => {
                  const [label, tone] = clientStatus(r);
                  const a = alerts[r.id];
                  const judged = r.goals.on_track + r.goals.at_risk + r.goals.off_track;
                  const worst: GoalState | null = r.goals.off_track ? "off_track" : r.goals.at_risk ? "at_risk" : judged ? "on_track" : null;
                  const change = r.spend !== null && r.spend_previous ? ((r.spend - r.spend_previous) / r.spend_previous) * 100 : null;
                  return (
                    <tr key={r.id}>
                      <td>
                        <Link href={workspaceHref(r.id)} className="row" style={{ gap: 10, color: "inherit" }}>
                          <span className="avatar">{initials(r.name)}</span>
                          <span>
                            <span style={{ fontWeight: 500 }}>{r.name}</span>
                            <div className="xsmall muted">{OBJECTIVE[r.objective]}</div>
                          </span>
                        </Link>
                      </td>
                      <td>
                        <Chip tone={tone} dot>
                          {label}
                        </Chip>
                        <div className="xsmall muted" style={{ marginTop: 2 }}>
                          {r.last_synced_at ? `Updated ${ago(r.last_synced_at)}` : r.accounts ? "Not imported yet" : " "}
                        </div>
                      </td>
                      <td className="num">
                        {r.mixed_currency ? (
                          <span className="small muted" title="This client's accounts use different currencies, so they are not added up.">
                            Mixed currencies
                          </span>
                        ) : (
                          <>
                            {money(r.spend, r.currency)}
                            <div className="xsmall muted">{change === null ? " " : `${change >= 0 ? "+" : ""}${change.toFixed(0)}% vs last month`}</div>
                          </>
                        )}
                      </td>
                      <td className="num">
                        {r.kpi ? (
                          <span title={r.kpi.reason ?? undefined}>
                            {kpiValue(r)}
                            <div className="xsmall muted">
                              {r.kpi.reason ? "Map conversions" : r.kpi.label}
                              {kpiTarget(r) ? ` · goal ${kpiTarget(r)}` : ""}
                            </div>
                          </span>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td>
                        {worst ? (
                          <Chip tone={GOAL_TONE[worst]} dot>
                            {r.goals.on_track} of {judged} on track
                          </Chip>
                        ) : (
                          <span className="small muted">{r.goals.unavailable + r.goals.no_data > 0 ? "Not measurable yet" : "No targets set"}</span>
                        )}
                        {worst && worst !== "on_track" && (
                          <div className="xsmall muted" style={{ marginTop: 2 }}>
                            {r.goals.off_track ? `${r.goals.off_track} ${GOAL_WORD.off_track}` : `${r.goals.at_risk} ${GOAL_WORD.at_risk}`}
                          </div>
                        )}
                      </td>
                      <td>
                        {r.accounts === 0 || r.plan?.name === "locked" ? (
                          <span className="small muted">—</span>
                        ) : a === undefined ? (
                          <span className="small muted">Checking…</span>
                        ) : a === "error" ? (
                          <span className="small muted">Unavailable</span>
                        ) : a.critical + a.warning === 0 ? (
                          <span className="small muted">None</span>
                        ) : (
                          <Link href={workspaceHref(r.id, "insights")}>
                            <Chip tone={a.critical ? "bad" : "warn"}>
                              {a.critical ? `${a.critical} critical` : `${a.warning} to review`}
                            </Chip>
                          </Link>
                        )}
                      </td>
                      <td className="num">
                        <RowActions row={r} canManage={canManage} onArchived={() => window.location.reload()} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <p className="xsmall muted" style={{ margin: 0 }}>
        Month to date in each client&apos;s own currency and time zone. Key result depends on each client&apos;s goal (ROAS for sales, cost per lead for leads,
        cost per click for traffic), so compare a client with its own goal, not with other clients. Alerts cover the last 30 days.
      </p>
      {canManage && <ArchivedClients org={org} onRestored={() => window.location.reload()} />}
    </div>
  );
}

