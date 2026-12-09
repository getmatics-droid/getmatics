"use client";

/*
 * Data sources: "Is my data complete and fresh, and if not, what do I do?"
 * Layout: Status board (dashboard-design skill): overall state first, then one row per
 * account with a coverage bar (requested history vs imported days), colour only on problems.
 */

import { ReactNode, useState } from "react";
import { AccountSync, api, GoogleAdsConnection, SyncStatus } from "@/lib/api";
import { ago, daysBetween, fmtDateTime, fmtDay, historyLabel, iso } from "@/lib/format";
import { handleError } from "@/lib/session";
import { CONNECTION, SYNC_STATE } from "@/lib/status";
import { IconAlert, IconCampaigns, IconCheckCircle, IconChevronRight, IconRefresh } from "@/components/icons";
import { Chip, Note, Progress } from "@/components/ui";
import { AccountPicker } from "./AccountPicker";
import { ServerSetupNote } from "./Setup";

function Coverage({ a }: { a: AccountSync }) {
  const today = iso(new Date());
  const span = Math.max(1, daysBetween(a.target_from, today));
  const pos = (d: string) => Math.max(0, Math.min(100, ((daysBetween(a.target_from, d) - 1) / span) * 100));
  const from = a.data_from && a.data_from > a.target_from ? a.data_from : a.target_from;
  return (
    <div title={a.data_from ? `Imported ${fmtDay(a.data_from, true)} – ${fmtDay(a.data_to, true)}` : "Nothing imported yet"}>
      <div className="coverage">
        <div className="target" style={{ left: 0, right: 0 }} />
        {a.data_from && a.data_to && (
          <div className={`have ${a.state === "up_to_date" ? "done" : ""}`} style={{ left: `${pos(from)}%`, width: `${Math.max(1.5, pos(a.data_to) - pos(from) + 100 / span)}%` }} />
        )}
      </div>
      <div className="coverage-axis">
        <span>{fmtDay(a.target_from, true)}</span>
        <span>{historyLabel(a.history_months)}</span>
        <span>Today</span>
      </div>
    </div>
  );
}

function AccountStatusRow({ a }: { a: AccountSync }) {
  const [label, tone] = SYNC_STATE[a.state];
  const busy = a.queued + a.running;
  return (
    <>
      <div className="status-row">
        <div style={{ minWidth: 0 }}>
          <div className="truncate" style={{ fontWeight: 500 }}>
            {a.name ?? a.customer_id}
          </div>
          <div className="xsmall muted tabular">
            {[a.customer_id, a.currency_code, a.time_zone].filter(Boolean).join(" · ")}
          </div>
        </div>
        <Coverage a={a} />
        <div className="small">
          <div className="tabular">{ago(a.last_synced_at)}</div>
          <div className="xsmall muted">{busy ? `${busy} job${busy === 1 ? "" : "s"} queued` : a.failed ? `${a.failed} failed` : "Nothing queued"}</div>
        </div>
        <div className="stack" style={{ gap: 6, justifyItems: "end" }}>
          <Chip tone={tone} dot>
            {label}
          </Chip>
          {a.state === "importing" && (
            <div style={{ width: 110 }}>
              <Progress value={a.progress} />
            </div>
          )}
        </div>
      </div>
      {a.errors.length > 0 && (
        <div style={{ padding: "0 20px 14px" }}>
          <Note tone="warn" icon={<IconAlert />} title="Google returned an error for this account">
            {a.errors.join(" · ")}
          </Note>
        </div>
      )}
      <details className="disclose" style={{ padding: "0 20px 14px" }}>
        <summary>
          <IconChevronRight size={14} /> Coverage by report
        </summary>
        <div className="table-wrap" style={{ marginTop: 8 }}>
          <table className="data">
            <thead>
              <tr>
                <th>Report</th>
                <th>From</th>
                <th>To</th>
                <th>Synced</th>
              </tr>
            </thead>
            <tbody>
              {a.reports.map((r) => (
                <tr key={r.report}>
                  <td>{r.title}</td>
                  <td className="tabular">{fmtDay(r.first_date, true)}</td>
                  <td className="tabular">{fmtDay(r.last_date, true)}</td>
                  <td className="tabular muted">{fmtDateTime(r.last_synced_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </>
  );
}

export function DataSources({
  workspaceId,
  conn,
  status,
  setConn,
  reloadStatus,
  head,
  returnedNote,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  status: SyncStatus | null;
  setConn: (c: GoogleAdsConnection) => void;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  head: ReactNode;
  returnedNote?: ReactNode;
}) {
  const [managing, setManaging] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [label, tone] = CONNECTION[conn.status];
  const accounts = status?.accounts ?? [];
  const attention = accounts.filter((a) => a.state === "attention").length;
  const importing = accounts.filter((a) => a.state === "importing" || a.state === "waiting").length;
  const lastSync = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
  const needsConnect = conn.status === "needs_reconnect" || conn.status === "disconnected" || conn.status === "not_connected";

  async function act(fn: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(handleError(err));
    } finally {
      setBusy(false);
    }
  }

  let overall: ReactNode;
  if (conn.status === "needs_reconnect") {
    overall = (
      <Note tone="bad" icon={<IconAlert />} title="Google Ads needs reconnecting" action={<a className="btn btn-primary btn-sm" href={api.googleAdsConnectUrl(workspaceId)}>Reconnect</a>}>
        Google stopped accepting our access, so data is no longer refreshing.
      </Note>
    );
  } else if (conn.status === "disconnected") {
    overall = (
      <Note tone="warn" icon={<IconAlert />} title="Google Ads is disconnected" action={conn.can_manage ? <a className="btn btn-primary btn-sm" href={api.googleAdsConnectUrl(workspaceId)}>Connect</a> : undefined}>
        Imported data stays available, but nothing new is imported.
      </Note>
    );
  } else if (attention) {
    overall = (
      <Note tone="warn" icon={<IconAlert />} title={`${attention} account${attention === 1 ? " needs" : "s need"} attention`}>
        See the account rows below.
      </Note>
    );
  } else if (importing) {
    overall = (
      <Note tone="busy" icon={<IconRefresh />} title={`Importing ${importing} of ${accounts.length} account${accounts.length === 1 ? "" : "s"}`}>
        Recent days first, then older history.
      </Note>
    );
  } else if (accounts.length) {
    overall = (
      <Note tone="good" icon={<IconCheckCircle />} title="All accounts up to date">
        Last refreshed {ago(lastSync)}.
      </Note>
    );
  }

  return (
    <>
      {head}
      <div className="stack">
        {returnedNote}
        <ServerSetupNote conn={conn} />
        {overall}
        {error && (
          <Note tone="bad" icon={<IconAlert />} title="That didn't work">
            {error}
          </Note>
        )}

        <section className="card">
          <div className="card-pad" style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
            <span className="icon-sq lg accent">
              <IconCampaigns size={20} />
            </span>
            <div className="grow" style={{ minWidth: 200 }}>
              <div className="row">
                <h2>Google Ads</h2>
                <Chip tone={tone} dot>
                  {label}
                </Chip>
              </div>
              <div className="small muted">
                {conn.google_email ? `${conn.google_email} · ` : ""}
                {conn.connected_at ? `connected ${fmtDay(conn.connected_at.slice(0, 10), true)}` : "not connected"}
                {conn.accounts_refreshed_at ? ` · list refreshed ${ago(conn.accounts_refreshed_at)}` : ""}
              </div>
            </div>
            {conn.can_manage && (
              <div className="row wrap">
                {needsConnect ? (
                  <a className="btn btn-primary" href={api.googleAdsConnectUrl(workspaceId)} aria-disabled={!conn.configured}>
                    {conn.status === "not_connected" ? "Connect" : "Reconnect"}
                  </a>
                ) : (
                  <>
                    <button className="btn btn-secondary" disabled={busy || managing} onClick={() => setManaging(true)}>
                      Manage accounts
                    </button>
                    <button
                      className="btn btn-secondary"
                      disabled={busy || accounts.length === 0}
                      onClick={() => act(() => reloadStatus(() => api.syncNow(workspaceId)))}
                    >
                      <IconRefresh /> Sync now
                    </button>
                  </>
                )}
                {conn.status !== "not_connected" && conn.status !== "disconnected" &&
                  (confirm ? (
                    <>
                      <button
                        className="btn btn-danger"
                        disabled={busy}
                        onClick={() =>
                          act(async () => {
                            setConn(await api.disconnectGoogleAds(workspaceId));
                            setConfirm(false);
                          })
                        }
                      >
                        Disconnect and revoke access
                      </button>
                      <button className="btn btn-ghost" onClick={() => setConfirm(false)}>
                        Keep connected
                      </button>
                    </>
                  ) : (
                    <button className="btn btn-ghost" onClick={() => setConfirm(true)} disabled={busy}>
                      Disconnect
                    </button>
                  ))}
              </div>
            )}
          </div>
          {conn.last_error && (
            <div style={{ padding: "0 22px 18px" }}>
              <Note tone="warn" icon={<IconAlert />} title="Last error from Google">
                {conn.last_error}
              </Note>
            </div>
          )}
        </section>

        {managing && (
          <AccountPicker
            workspaceId={workspaceId}
            conn={conn}
            mode="manage"
            onCancel={() => setManaging(false)}
            onSaved={(c) => {
              setConn(c);
              setManaging(false);
              void reloadStatus();
            }}
          />
        )}

        <section className="card" style={{ overflow: "hidden" }}>
          <div className="card-head" style={{ paddingBottom: 12 }}>
            <h2>Import status</h2>
            <span className="xsmall muted">Last 3 days every 6 h · last 30 days daily · last 90 days weekly</span>
          </div>
          {accounts.length === 0 ? (
            <div className="empty" style={{ borderTop: "1px solid var(--line)" }}>
              <p>No accounts are being imported. Choose accounts to start.</p>
              {conn.can_manage && !needsConnect && (
                <button className="btn btn-primary" onClick={() => setManaging(true)}>
                  Choose accounts
                </button>
              )}
            </div>
          ) : (
            <div style={{ borderTop: "1px solid var(--line)" }}>
              <div className="status-row head">
                <span>Account</span>
                <span>History imported</span>
                <span>Last synced</span>
                <span style={{ textAlign: "right" }}>State</span>
              </div>
              {accounts.map((a) => (
                <div key={a.customer_id} style={{ borderTop: "1px solid var(--line)" }}>
                  <AccountStatusRow a={a} />
                </div>
              ))}
            </div>
          )}
          {status && (
            <div className="card-foot">
              <span className="xsmall muted">Google Ads API use today</span>
              <span className="row" style={{ gap: 12, minWidth: 260 }}>
                <span className="grow">
                  <div className="meter" title={`${status.operations_today} of ${status.operation_limit} operations`}>
                    <div style={{ width: `${Math.min(100, (status.operations_today / Math.max(1, status.operation_limit)) * 100)}%` }} />
                  </div>
                </span>
                <span className="xsmall tabular">
                  {status.operations_today.toLocaleString()} / {status.operation_limit.toLocaleString()}
                </span>
              </span>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
