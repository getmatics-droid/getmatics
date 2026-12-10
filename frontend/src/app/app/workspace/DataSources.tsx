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
import { CONNECTION, HISTORY_STATE, RECENT_STATE, SYNC_STATE } from "@/lib/status";
import { IconAlert, IconCampaigns, IconCheckCircle, IconChevronRight, IconRefresh } from "@/components/icons";
import { Chip, Note, Progress, Tone } from "@/components/ui";
import { CATEGORY_LABEL, SourceCategory, SOURCES } from "@/lib/modules";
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

function AccountStatusRow({
  a,
  canManage,
  busy,
  onRetry,
  onPause,
  onDelete,
}: {
  a: AccountSync;
  canManage: boolean;
  busy: boolean;
  onRetry: (jobId: string) => void;
  onPause: (paused: boolean) => void;
  /** Owners and admins only: permanently delete this account's imported data. */
  onDelete?: (confirm: string) => Promise<void>;
}) {
  const [label, tone] = SYNC_STATE[a.state];
  const [rLabel, rTone] = RECENT_STATE[a.recent.state];
  const [hLabel, hTone] = HISTORY_STATE[a.history.state];
  const open = a.queued + a.running;
  const historyOpen = a.history.state !== "complete" && a.history.state !== "waiting";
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
          <div className="xsmall muted">{open ? `${open} job${open === 1 ? "" : "s"} queued` : a.failed ? `${a.failed} failed` : "Nothing queued"}</div>
          {a.last_attempt_at && a.last_attempt_at !== a.last_synced_at && (
            <div className="xsmall muted" title={fmtDateTime(a.last_attempt_at)}>
              Last attempt {ago(a.last_attempt_at)}
            </div>
          )}
        </div>
        <div className="stack" style={{ gap: 6, justifyItems: "end" }}>
          <Chip tone={tone} dot>
            {label}
          </Chip>
          {a.history.state === "importing" && (
            <div style={{ width: 110 }}>
              <Progress value={a.progress} />
            </div>
          )}
        </div>
      </div>
      <div className="sync-lines">
        <div>
          <span className="xsmall muted">Recent data</span>
          <Chip tone={rTone}>{rLabel}</Chip>
          <span className="xsmall ink-2">{a.recent.detail}</span>
        </div>
        <div>
          <span className="xsmall muted">Historical import</span>
          <Chip tone={hTone}>{hLabel}</Chip>
          <span className="xsmall ink-2">{a.history.detail}</span>
          {canManage && historyOpen && (
            <button className="btn-link xsmall" disabled={busy} onClick={() => onPause(!a.history.paused)}>
              {a.history.paused ? "Resume history import" : "Pause history import"}
            </button>
          )}
        </div>
      </div>
      {a.failed_jobs.length > 0 && (
        <div style={{ padding: "0 20px 14px" }}>
          <Note tone="warn" icon={<IconAlert />} title={`${a.failed_jobs.length} import${a.failed_jobs.length === 1 ? "" : "s"} failed`}>
            <ul className="failed-jobs">
              {a.failed_jobs.map((f) => (
                <li key={f.id}>
                  <span className="grow">
                    <strong>{f.title}</strong>{" "}
                    <span className="muted tabular">
                      {f.kind === "recent" || f.kind === "entities" ? "recent" : "history"} · {fmtDay(f.date_from, true)} – {fmtDay(f.date_to, true)}
                    </span>
                    {f.error && <span className="xsmall muted" style={{ display: "block" }}>{f.error}</span>}
                  </span>
                  {canManage && (
                    <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => onRetry(f.id)}>
                      <IconRefresh /> Retry
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </Note>
        </div>
      )}
      <details className="disclose" style={{ padding: "0 20px 14px" }}>
        <summary>
          <IconChevronRight size={14} /> Coverage by report ({a.history.complete_reports} of {a.history.applicable_reports} complete)
        </summary>
        <div className="table-wrap" style={{ marginTop: 8 }}>
          <table className="data">
            <thead>
              <tr>
                <th>Report</th>
                <th>Requested from</th>
                <th>Imported</th>
                <th>Synced</th>
                <th>State</th>
              </tr>
            </thead>
            <tbody>
              {a.reports.map((r) => {
                const [rl, rt] = HISTORY_STATE[r.state];
                return (
                  <tr key={r.report} className={r.applies ? "" : "muted"}>
                    <td>{r.title}</td>
                    <td className="tabular">{fmtDay(r.requested_from, true)}</td>
                    <td className="tabular">{r.first_date ? `${fmtDay(r.first_date, true)} – ${fmtDay(r.last_date, true)}` : "—"}</td>
                    <td className="tabular muted">{fmtDateTime(r.last_synced_at)}</td>
                    <td>
                      <Chip tone={rt}>{rl}</Chip>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="xsmall muted" style={{ marginTop: 6 }}>
          &quot;Not used&quot; reports don&apos;t apply to this account&apos;s campaign types. History is complete only when every used report reaches the requested start date.
        </p>
      </details>
      {onDelete && <DeleteData a={a} busy={busy} onDelete={onDelete} />}
    </>
  );
}

/** Permanently delete one account's imported data. The person types the account ID to confirm. */
function DeleteData({ a, busy, onDelete }: { a: AccountSync; busy: boolean; onDelete: (confirm: string) => Promise<void> }) {
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const match = typed.replace(/-/g, "").trim() === a.customer_id.replace(/-/g, "");
  if (!open) {
    return (
      <div style={{ padding: "0 20px 14px" }}>
        <button className="btn-link xsmall muted" onClick={() => setOpen(true)}>
          Delete imported data…
        </button>
      </div>
    );
  }
  return (
    <div style={{ padding: "0 20px 14px" }}>
      <Note
        tone="bad"
        icon={<IconAlert />}
        title={`Delete everything imported for ${a.name ?? a.customer_id}?`}
      >
        <p style={{ margin: "0 0 8px" }}>
          This permanently removes its reports, settings, import history and conversion mapping from this workspace, and stops importing it. Nothing changes in Google
          Ads. You can choose the account again later to re-import what Google still keeps. This cannot be undone.
        </p>
        <div className="row wrap" style={{ gap: 8 }}>
          <input
            className="input"
            style={{ maxWidth: 220, height: 34 }}
            placeholder={`Type ${a.customer_id}`}
            aria-label="Type the account ID to confirm"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
          />
          <button className="btn btn-danger btn-sm" disabled={!match || busy} onClick={() => onDelete(typed)}>
            Delete data
          </button>
          <button className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
            Cancel
          </button>
        </div>
      </Note>
    </div>
  );
}

/** "in 3 h" / "shortly" for a time in the future. */
function until(s: string): string {
  const mins = Math.round((new Date(s).getTime() - Date.now()) / 60000);
  if (mins <= 5) return "shortly";
  if (mins < 60) return `in ${mins} min`;
  const h = Math.round(mins / 60);
  return h < 48 ? `in ${h} h` : `in ${Math.round(h / 24)} days`;
}

type Act = (fn: () => Promise<void>) => Promise<void>;

/** The organization's Google logins: shared by every workspace in it. */
function Logins({ workspaceId, conn, busy, act, setConn }: { workspaceId: string; conn: GoogleAdsConnection; busy: boolean; act: Act; setConn: (c: GoogleAdsConnection) => void }) {
  const [confirm, setConfirm] = useState<string | null>(null);
  return (
    <div style={{ borderTop: "1px solid var(--line)" }}>
      <div className="card-head" style={{ paddingBottom: 6 }}>
        <span className="small" style={{ fontWeight: 500 }}>
          Google logins <span className="muted" style={{ fontWeight: 400 }}>· shared by every workspace in this organization</span>
        </span>
        {conn.can_manage && conn.configured && (
          <a className="btn-link small" href={api.googleAdsConnectUrl(workspaceId)}>
            Add another login
          </a>
        )}
      </div>
      <div className="login-list">
        {conn.logins.map((l) => {
          const [label, tone] = CONNECTION[l.status];
          const reconnect = l.status === "needs_reconnect" || l.status === "disconnected";
          return (
            <div className="login-row" key={l.id}>
              <span className="grow truncate">
                <span className="small">{l.google_email ?? "Google login"}</span>
                <span className="xsmall muted" style={{ display: "block" }}>
                  {l.connected_at ? `connected ${fmtDay(l.connected_at.slice(0, 10), true)}` : "not connected"}
                  {l.accounts_refreshed_at ? ` · list refreshed ${ago(l.accounts_refreshed_at)}` : ""}
                </span>
              </span>
              <Chip tone={tone} dot>
                {label}
              </Chip>
              {conn.can_manage && reconnect && (
                <a className="btn btn-secondary btn-sm" href={api.googleAdsConnectUrl(workspaceId)}>
                  Reconnect
                </a>
              )}
              {l.can_manage && l.status !== "disconnected" &&
                (confirm === l.id ? (
                  <span className="row">
                    <button
                      className="btn btn-danger btn-sm"
                      disabled={busy}
                      onClick={() =>
                        act(async () => {
                          setConn(await api.disconnectGoogleLogin(workspaceId, l.id));
                          setConfirm(null);
                        })
                      }
                    >
                      Disconnect everywhere
                    </button>
                    <button className="btn btn-ghost btn-sm" onClick={() => setConfirm(null)}>
                      Keep
                    </button>
                  </span>
                ) : (
                  <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setConfirm(l.id)}>
                    Disconnect
                  </button>
                ))}
            </div>
          );
        })}
      </div>
      {confirm && (
        <p className="xsmall muted" style={{ padding: "0 22px 14px" }}>
          Every workspace that uses this login stops importing. Data already imported stays. Access is revoked at Google.
        </p>
      )}
    </div>
  );
}

/** Accounts imported in more than one workspace (set up before the one-workspace rule). */
function Duplicates({ workspaceId, conn, busy, act, setConn }: { workspaceId: string; conn: GoogleAdsConnection; busy: boolean; act: Act; setConn: (c: GoogleAdsConnection) => void }) {
  const dups = conn.accounts.filter((a) => a.selected && a.also_in.length > 0);
  if (dups.length === 0) return null;
  return (
    <Note tone="warn" icon={<IconAlert />} title={dups.length === 1 ? "One account is imported twice" : `${dups.length} accounts are imported twice`}>
      <p className="small" style={{ margin: "0 0 8px" }}>
        An ad account now belongs to one workspace. Choose where each one stays. The other workspace keeps what it already imported but stops importing it.
      </p>
      <ul className="failed-jobs">
        {dups.map((a) => (
          <li key={a.customer_id}>
            <span className="grow">
              <strong>{a.name ?? a.customer_id}</strong> <span className="muted">is also in {a.also_in.join(", ")}</span>
            </span>
            {conn.can_manage && (
              <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act(async () => setConn(await api.keepAccountHere(workspaceId, a.customer_id)))}>
                Keep it here only
              </button>
            )}
          </li>
        ))}
      </ul>
    </Note>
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
  isAdmin = false,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  status: SyncStatus | null;
  setConn: (c: GoogleAdsConnection) => void;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  head: ReactNode;
  returnedNote?: ReactNode;
  isAdmin?: boolean;
}) {
  const [managing, setManaging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [label, tone] = CONNECTION[conn.status];
  const accounts = status?.accounts ?? [];
  const summary = status?.summary;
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
  } else if (summary?.state === "attention") {
    overall = (
      <Note tone="warn" icon={<IconAlert />} title="Needs attention">
        {summary.message} See the account rows below.
      </Note>
    );
  } else if (summary?.state === "importing" || summary?.state === "waiting") {
    overall = (
      <Note tone="busy" icon={<IconRefresh />} title="Importing">
        {summary.message} Recent days first, then older history.
      </Note>
    );
  } else if (summary?.state === "partial") {
    overall = (
      <Note tone="neutral" icon={<IconAlert />} title="Some data is incomplete">
        {summary.message} See &quot;Recent data&quot; and &quot;Historical import&quot; below.
      </Note>
    );
  } else if (summary?.state === "up_to_date") {
    overall = (
      <Note tone="good" icon={<IconCheckCircle />} title="Up to date">
        {summary.message} Last refreshed {ago(lastSync)}.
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
        <Duplicates workspaceId={workspaceId} conn={conn} busy={busy} act={act} setConn={setConn} />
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
                {conn.google_email && conn.logins.length === 0 ? `${conn.google_email} · ` : ""}
                {conn.connected_at ? `connected ${fmtDay(conn.connected_at.slice(0, 10), true)}` : "not connected"}
                {conn.accounts_refreshed_at ? ` · list refreshed ${ago(conn.accounts_refreshed_at)}` : ""}
              </div>
              <div className="xsmall muted" style={{ marginTop: 2 }}>
                Read-only: getmatics reads reports and settings and never changes your campaigns.
                {status?.next_run_at && conn.status === "connected" ? ` Next refresh ${until(status.next_run_at)}.` : ""}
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
          {conn.logins.length > 0 && (
            <Logins workspaceId={workspaceId} conn={conn} busy={busy} act={act} setConn={setConn} />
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
                  <AccountStatusRow
                    a={a}
                    canManage={status?.can_manage ?? false}
                    busy={busy}
                    onRetry={(jobId) => act(() => reloadStatus(() => api.retrySyncJob(workspaceId, jobId)))}
                    onPause={(paused) => act(() => reloadStatus(() => api.setHistoryPaused(workspaceId, a.customer_id, paused)))}
                    onDelete={
                      isAdmin
                        ? (confirm) =>
                            act(async () => {
                              setConn(await api.deleteAccountData(workspaceId, a.customer_id, confirm));
                              await reloadStatus();
                            })
                        : undefined
                    }
                  />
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

        <IntegrationCatalog googleLabel={label} googleTone={tone} />
      </div>
    </>
  );
}

/** Every source the product knows about, by category. Planned ones are labelled and have no buttons. */
function IntegrationCatalog({ googleLabel, googleTone }: { googleLabel: string; googleTone: Tone }) {
  const cats = Object.keys(CATEGORY_LABEL) as SourceCategory[];
  return (
    <section className="card">
      <div className="card-head">
        <h2>All integrations</h2>
        <span className="xsmall muted">Only connected sources feed numbers. Planned ones are not available yet.</span>
      </div>
      <div className="catalog-groups">
        {cats.map((cat) => (
          <div key={cat} className="catalog-group">
            <div className="xsmall muted catalog-cat">{CATEGORY_LABEL[cat]}</div>
            <div className="catalog">
              {SOURCES.filter((src) => src.category === cat).map((src) => (
                <div key={src.id} className={`catalog-item ${src.status}`}>
                  <div className="spread">
                    <strong>{src.name}</strong>
                    {src.status === "available" ? (
                      <Chip tone={googleTone} dot>
                        {googleLabel}
                      </Chip>
                    ) : (
                      <Chip>Planned</Chip>
                    )}
                  </div>
                  <span className="small muted">{src.provides}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
