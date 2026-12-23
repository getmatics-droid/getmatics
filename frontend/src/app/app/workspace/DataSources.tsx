"use client";

/*
 * Integrations: "What do I connect next, and is what I connected working?"
 * One row per platform, each with exactly one next step. Platforms that need something
 * (connect, reconnect, choose accounts) come first, connected ones after. Everything
 * else (accounts, logins, import status, conversions) opens in place under its row.
 */

import { ReactNode, useEffect, useState } from "react";
import { AccountSync, AdConnection, AdPlatform, api, GoogleAdsConnection, ShopifyConnection, SyncStatus, WebProduct, WebSources } from "@/lib/api";
import { ago, daysBetween, fmtDateTime, fmtDay, historyLabel, iso } from "@/lib/format";
import { handleError } from "@/lib/session";
import { CONNECTION, HISTORY_STATE, RECENT_STATE, SYNC_STATE } from "@/lib/status";
import { GoogleAdsMark, IconAlert, IconCart, IconCheckCircle, IconChevronDown, IconChevronRight, IconRefresh, MetaAdsMark } from "@/components/icons";
import { Chip, Note, Progress, Tone } from "@/components/ui";
import { sourcesFor } from "@/lib/modules";
import { AccountPicker } from "./AccountPicker";
import { ServerSetupNote } from "./Setup";
import { SHOPIFY_RETURN, SHOPIFY_STATE, ShopifyPanel, storeLabel } from "./Shopify";
import { PRODUCT, WEB_RETURN, WEB_STATE, WebPanel } from "./GoogleWeb";
import { META_RETURN, MetaAdsPanel } from "./MetaAds";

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
  // Shown at once when something is unfinished; a healthy account keeps them under "Import details".
  const lines = (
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
  );
  return (
    <>
      <div className="status-row">
        <div style={{ minWidth: 0 }}>
          <div className="truncate" style={{ fontWeight: 500 }}>
            {a.name ?? a.customer_id}
          </div>
          <div className="xsmall muted tabular row" style={{ gap: 6 }}>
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
      {a.state !== "up_to_date" && lines}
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
          <IconChevronRight size={14} /> Import details
        </summary>
        {a.state === "up_to_date" && <div style={{ margin: "10px -20px 0" }}>{lines}</div>}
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
        {onDelete && <DeleteData a={a} busy={busy} onDelete={onDelete} />}
      </details>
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
      <div style={{ marginTop: 10 }}>
        <button className="btn-link xsmall muted" onClick={() => setOpen(true)}>
          Delete imported data…
        </button>
      </div>
    );
  }
  return (
    <div style={{ marginTop: 10 }}>
      <Note
        tone="bad"
        icon={<IconAlert />}
        title={`Delete everything imported for ${a.name ?? a.customer_id}?`}
      >
        <p style={{ margin: "0 0 8px" }}>
          This permanently removes its reports, settings, import history and conversion mapping from this workspace, and stops importing it. Nothing changes in{" "}
          {a.platform === "meta_ads" ? "Meta" : "Google"} Ads. You can choose the account again later to re-import what Google still keeps. This cannot be undone.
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

/** One platform's ad accounts with their import state. */
function ImportList({
  workspaceId,
  platform,
  status,
  isAdmin,
  busy,
  act,
  reloadStatus,
  onDeleted,
}: {
  workspaceId: string;
  platform: AdPlatform;
  status: SyncStatus | null;
  isAdmin: boolean;
  busy: boolean;
  act: Act;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  onDeleted: (c: AdConnection) => void;
}) {
  const accounts = platformAccounts(status, platform);
  if (accounts.length === 0) return null;
  return (
    <div className="platform-section" style={{ padding: 0 }}>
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
                      onDeleted(await api.deleteAccountData(workspaceId, a.customer_id, confirm, platform));
                      await reloadStatus();
                    })
                : undefined
            }
          />
        </div>
      ))}
    </div>
  );
}

function platformAccounts(status: SyncStatus | null, platform: AdPlatform): AccountSync[] {
  return (status?.accounts ?? []).filter((a) => (a.platform ?? "google_ads") === platform);
}

/** What opens under the Google Ads row. */
function GooglePanel({
  workspaceId,
  conn,
  setConn,
  status,
  reloadStatus,
  imports,
  busy,
  act,
  onClose,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  setConn: (c: GoogleAdsConnection) => void;
  status: SyncStatus | null;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  imports: ReactNode;
  busy: boolean;
  act: Act;
  onClose: () => void;
}) {
  const [managing, setManaging] = useState(false);
  const connected = conn.status === "connected" || conn.status === "error";
  const none = !conn.accounts.some((a) => a.selected);
  const picking = connected && conn.can_manage && (managing || none);
  return (
    <>
      {conn.last_error && (
        <div className="platform-section">
          <Note tone="warn" icon={<IconAlert />} title="Last error from Google">
            {conn.last_error}
          </Note>
        </div>
      )}
      {picking ? (
        <div className="platform-section">
          <AccountPicker
            workspaceId={workspaceId}
            conn={conn}
            mode="manage"
            onCancel={() => (none ? onClose() : setManaging(false))}
            onSaved={(c) => {
              setConn(c);
              setManaging(false);
              void reloadStatus();
            }}
          />
        </div>
      ) : (
        connected &&
        conn.can_manage && (
          <div className="platform-section platform-tools">
            <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => setManaging(true)}>
              Choose accounts
            </button>
            <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act(() => reloadStatus(() => api.syncNow(workspaceId)))}>
              <IconRefresh /> Sync now
            </button>
            {status?.next_run_at && <span className="xsmall muted">Next refresh {until(status.next_run_at)}</span>}
          </div>
        )
      )}
      {imports}
      {conn.logins.length > 0 && <Logins workspaceId={workspaceId} conn={conn} busy={busy} act={act} setConn={setConn} />}
      {status && status.operations_today > 0 && (
        <div className="card-foot">
          <span className="xsmall muted">Google Ads API use today</span>
          <span className="xsmall tabular">
            {status.operations_today.toLocaleString()} / {status.operation_limit.toLocaleString()}
          </span>
        </div>
      )}
    </>
  );
}

type RowId = "google-ads" | "meta-ads" | "shopify" | "analytics" | "search_console";

interface PlatformRow {
  id: RowId;
  name: string;
  mark: ReactNode;
  color?: string;
  /** Lower comes first in "Next steps"; null = connected, nothing to do. */
  todo: number | null;
  chip: [string, Tone];
  /** One sentence: the next step, or what is connected. */
  line: string;
  hint?: string;
  /** The one next step. Without it the row only offers its details. */
  step?: { label: string; href?: string; disabled?: boolean };
  canManage: boolean;
  note?: { title: string; text?: string; error: boolean };
  panel?: ReactNode;
}

const FIX = 0;
const FINISH = 1;
const CONNECT = 2;

function PlatformItem({ row, open, onToggle, error }: { row: PlatformRow; open: boolean; onToggle: () => void; error: string | null }) {
  const attention = row.chip[1] === "warn" || row.chip[1] === "bad";
  const panelId = `${row.id}-panel`;
  const step = row.canManage ? row.step : undefined;
  return (
    <li className="platform" id={row.id}>
      <div className="platform-row">
        <span className="platform-logo" style={{ color: row.color }}>
          {row.mark}
        </span>
        <div className="platform-text">
          <div className="row wrap" style={{ gap: 8 }}>
            <h3>{row.name}</h3>
            <Chip tone={row.chip[1]} dot>
              {row.chip[0]}
            </Chip>
          </div>
          <p className="small ink-2">{row.line}</p>
          {row.hint && <p className="xsmall muted">{row.hint}</p>}
          {row.todo !== null && !row.canManage && <p className="xsmall muted">Ask an owner, admin or manager of this workspace to do this.</p>}
        </div>
        <div className="platform-actions">
          {step?.href && (
            <a className="btn btn-primary" href={step.href} aria-disabled={step.disabled}>
              {step.label}
              <span className="sr-only"> {row.name}</span>
            </a>
          )}
          {step && !step.href && !open && (
            <button className="btn btn-primary" disabled={step.disabled} aria-expanded={false} onClick={onToggle}>
              {step.label}
              <span className="sr-only"> {row.name}</span>
            </button>
          )}
          {row.panel && (!step || step.href || open) && (
            <button className="btn btn-secondary" aria-expanded={open} aria-controls={open ? panelId : undefined} onClick={onToggle}>
              {open ? "Close" : row.todo === null && attention ? "Review" : row.canManage ? "Manage" : "Details"}
              <span className="sr-only"> {row.name}</span>
              <IconChevronDown style={{ transform: open ? "rotate(180deg)" : undefined }} />
            </button>
          )}
        </div>
      </div>
      {row.note && (
        <div className="platform-note">
          <Note tone={row.note.error ? "bad" : "good"} icon={row.note.error ? <IconAlert /> : <IconCheckCircle />} title={row.note.title}>
            {row.note.text}
          </Note>
        </div>
      )}
      {open && row.panel && (
        <div className="platform-panel" id={panelId}>
          {error && (
            <div className="platform-section">
              <Note tone="bad" icon={<IconAlert />} title="That didn't work">
                {error}
              </Note>
            </div>
          )}
          {row.panel}
        </div>
      )}
    </li>
  );
}

/** Chip and sentence for an ad platform that is connected and has accounts. */
function adState(accounts: AccountSync[], picked: number): { chip: [string, Tone]; line: string } {
  const order = ["attention", "waiting", "importing", "partial", "up_to_date"] as const;
  const worst = order.find((o) => accounts.some((a) => a.state === o));
  const last = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
  const count = `${picked} ad account${picked === 1 ? "" : "s"}`;
  const n = accounts.filter((a) => a.state === worst).length;
  const detail =
    worst === "attention"
      ? `${n} need${n === 1 ? "s" : ""} attention`
      : worst === "waiting"
        ? "the first import starts shortly"
        : worst === "importing"
          ? "importing recent days first, then older history"
          : last
            ? `synced ${ago(last)}`
            : "";
  return { chip: worst ? SYNC_STATE[worst] : CONNECTION.connected, line: [count, detail].filter(Boolean).join(" · ") };
}

export function DataSources({
  workspaceId,
  conn,
  status,
  setConn,
  reloadStatus,
  head,
  googleReturned,
  isAdmin = false,
  shop,
  setShop,
  shopifyReturned,
  web,
  setWeb,
  webReturned,
  meta,
  setMeta,
  metaReturned,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  status: SyncStatus | null;
  setConn: (c: GoogleAdsConnection) => void;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  head: ReactNode;
  googleReturned?: PlatformRow["note"];
  isAdmin?: boolean;
  shop: ShopifyConnection | null;
  setShop: (c: ShopifyConnection) => void;
  shopifyReturned?: string | null;
  web: WebSources | null;
  setWeb: (w: WebSources) => void;
  webReturned?: string | null;
  meta: AdConnection | null;
  setMeta: (c: AdConnection) => void;
  metaReturned?: string | null;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<RowId | null>(null);
  // A row to open and scroll to: from a link (#shopify) or on the way back from signing in.
  const [target, setTarget] = useState<string | null>(null);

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
  const toggle = (id: RowId | null) => {
    setError(null);
    setOpen(id);
  };
  const close = () => toggle(null);

  const rows: PlatformRow[] = [];

  // ---------- Google Ads ----------
  {
    const picked = conn.accounts.filter((a) => a.selected).length;
    const base = {
      id: "google-ads" as const,
      name: "Google Ads",
      mark: <GoogleAdsMark size={24} />,
      canManage: conn.can_manage,
      note: googleReturned,
    };
    const panel = (
      <GooglePanel
        workspaceId={workspaceId}
        conn={conn}
        setConn={setConn}
        status={status}
        reloadStatus={reloadStatus}
        busy={busy}
        act={act}
        onClose={close}
        imports={<ImportList workspaceId={workspaceId} platform="google_ads" status={status} isAdmin={isAdmin} busy={busy} act={act} reloadStatus={reloadStatus} onDeleted={setConn} />}
      />
    );
    const signIn = { href: api.googleAdsConnectUrl(workspaceId), disabled: !conn.configured };
    if (conn.status === "not_connected") {
      rows.push({
        ...base,
        todo: CONNECT,
        chip: CONNECTION.not_connected,
        line: "Sign in with Google, then choose the ad accounts to import.",
        step: { label: "Connect", ...signIn },
        panel: picked ? panel : undefined,
      });
    } else if (conn.status === "needs_reconnect" || conn.status === "disconnected") {
      rows.push({
        ...base,
        todo: FIX,
        chip: CONNECTION[conn.status],
        line:
          conn.status === "disconnected"
            ? "Imported data stays available, but nothing new is imported. Sign in with Google again to resume."
            : "Google stopped accepting our access, so data is no longer refreshing. Sign in with Google again.",
        step: { label: "Reconnect", ...signIn },
        panel,
      });
    } else if (picked === 0) {
      rows.push({ ...base, todo: FINISH, chip: ["One step left", "busy"], line: "You are signed in. Now choose the ad accounts to import.", step: { label: "Choose accounts" }, panel });
    } else {
      const st = adState(platformAccounts(status, "google_ads"), picked);
      rows.push({ ...base, todo: null, ...st, chip: conn.status === "error" ? CONNECTION.error : st.chip, panel });
    }
  }

  // ---------- Meta Ads ----------
  const metaPicked = meta?.accounts.filter((a) => a.selected).length ?? 0;
  // Without a Meta app on the server it is only listed as planned, except to the people who can set it up.
  const metaListed = !!meta && (meta.configured || meta.status !== "not_connected" || metaPicked > 0 || meta.can_manage);
  if (meta && metaListed) {
    const m = metaReturned ? META_RETURN[metaReturned] : undefined;
    const base = {
      id: "meta-ads" as const,
      name: "Meta Ads",
      mark: <MetaAdsMark size={24} />,
      canManage: meta.can_manage,
      // Signed in with nothing chosen yet: the row itself says what to do next.
      note: m && (m.error || metaPicked > 0) ? { ...m, text: m.error ? m.text : undefined } : undefined,
    };
    const panel = (
      <MetaAdsPanel
        workspaceId={workspaceId}
        meta={meta}
        setMeta={setMeta}
        reloadStatus={reloadStatus}
        busy={busy}
        act={act}
        onClose={close}
        imports={<ImportList workspaceId={workspaceId} platform="meta_ads" status={status} isAdmin={isAdmin} busy={busy} act={act} reloadStatus={reloadStatus} onDeleted={setMeta} />}
      />
    );
    const signIn = { href: api.metaAdsConnectUrl(workspaceId), disabled: !meta.configured };
    if (meta.status === "not_connected") {
      rows.push({
        ...base,
        todo: CONNECT,
        chip: CONNECTION.not_connected,
        line: "Facebook and Instagram ads. Sign in with Facebook, then choose the ad accounts to import.",
        hint: meta.configured ? "While the getmatics Meta app is in development, only people added to it as testers can connect." : undefined,
        step: { label: "Connect", ...signIn },
        panel: !meta.configured || metaPicked ? panel : undefined,
      });
    } else if (meta.status === "needs_reconnect" || meta.status === "disconnected") {
      rows.push({
        ...base,
        todo: FIX,
        chip: CONNECTION[meta.status],
        line:
          meta.status === "disconnected"
            ? "Imported data stays available, but nothing new is imported. Sign in with Facebook again to resume."
            : "Meta stopped accepting our access, so data is no longer refreshing. Sign in with Facebook again.",
        step: { label: "Reconnect", ...signIn },
        panel,
      });
    } else if (metaPicked === 0) {
      rows.push({ ...base, todo: FINISH, chip: ["One step left", "busy"], line: "You are signed in. Now choose the ad accounts to import.", step: { label: "Choose accounts" }, panel });
    } else {
      const st = adState(platformAccounts(status, "meta_ads"), metaPicked);
      rows.push({ ...base, todo: null, ...st, chip: meta.status === "error" ? CONNECTION.error : st.chip, panel });
    }
  }

  // ---------- Shopify ----------
  if (shop) {
    const stores = shop.stores;
    const live = stores.filter((s) => s.status === "connected");
    const m = shopifyReturned ? SHOPIFY_RETURN[shopifyReturned] : undefined;
    const base = {
      id: "shopify" as const,
      name: "Shopify",
      mark: <IconCart size={22} />,
      color: "var(--c-growth)",
      canManage: shop.can_manage,
      note: m,
      panel: <ShopifyPanel workspaceId={workspaceId} shop={shop} setShop={setShop} busy={busy} act={act} />,
    };
    if (stores.length === 0) {
      rows.push({
        ...base,
        todo: CONNECT,
        chip: CONNECTION.not_connected,
        line: "Real sales, refunds and profit. Type your store address, then approve in Shopify.",
        step: { label: "Connect" },
      });
    } else if (live.length === 0) {
      const s = stores[0];
      rows.push({
        ...base,
        todo: FIX,
        chip: SHOPIFY_STATE[s.sync_state],
        line: `${storeLabel(s)}: imported orders stay available, but nothing new is imported. Approve access in Shopify again.`,
        step: { label: "Reconnect", href: api.shopifyConnectUrl(workspaceId, s.shop_domain), disabled: !shop.configured },
      });
    } else {
      const worst = stores.find((s) => s.status !== "connected" || s.sync_state === "error" || s.sync_state === "needs_attention") ?? stores.find((s) => s.sync_state !== "up_to_date") ?? stores[0];
      rows.push({
        ...base,
        todo: null,
        chip: SHOPIFY_STATE[worst.sync_state],
        line: [stores.length === 1 ? storeLabel(stores[0]) : `${stores.length} stores`, worst.orders_synced_at ? `synced ${ago(worst.orders_synced_at)}` : ""].filter(Boolean).join(" · "),
      });
    }
  }

  // ---------- Google Analytics 4 and Search Console ----------
  if (web?.enabled) {
    const [returnedProduct, result] = (webReturned ?? "").split(":");
    for (const product of ["analytics", "search_console"] as WebProduct[]) {
      const p = PRODUCT[product];
      const sources = web.sources.filter((s) => s.product === product);
      const logins = web.logins.filter((l) => l.product === product);
      const signedIn = logins.some((l) => l.status === "connected");
      const m = returnedProduct === product ? WEB_RETURN[result] : undefined;
      const base = {
        id: product,
        name: p.name,
        mark: p.icon(22),
        color: p.color,
        canManage: web.can_manage,
        note:
          m && (m.error || sources.length > 0)
            ? { title: m.title, error: m.error, text: m.error ? m.text.replace("{name}", p.name) : undefined }
            : undefined,
      };
      const panel = <WebPanel workspaceId={workspaceId} product={product} web={web} setWeb={setWeb} busy={busy} act={act} onClose={close} />;
      const signIn = { href: api.webConnectUrl(workspaceId, product), disabled: !web.configured };
      if (sources.length === 0 && signedIn) {
        rows.push({ ...base, todo: FINISH, chip: ["One step left", "busy"], line: `You are signed in. Now choose the ${p.item} to import.`, step: { label: `Choose ${p.item}` }, panel });
      } else if (sources.length === 0 && !logins.some((l) => l.status === "needs_reconnect")) {
        rows.push({
          ...base,
          todo: CONNECT,
          chip: CONNECTION.not_connected,
          line: `${product === "analytics" ? "Website traffic and key events" : "Organic Google searches and rankings"}. Sign in with Google, then choose the ${p.item} to import.`,
          step: { label: "Connect", ...signIn },
        });
      } else if (!sources.some((s) => s.status === "connected")) {
        rows.push({
          ...base,
          todo: FIX,
          chip: sources.length ? WEB_STATE[sources[0].sync_state] : CONNECTION.needs_reconnect,
          line: "Imported figures stay available, but nothing new is imported. Sign in with Google again.",
          step: { label: "Reconnect", ...signIn },
          panel,
        });
      } else {
        const worst = sources.find((s) => s.status !== "connected" || s.sync_state === "error" || s.sync_state === "needs_attention") ?? sources.find((s) => s.sync_state !== "up_to_date") ?? sources[0];
        rows.push({
          ...base,
          todo: null,
          chip: WEB_STATE[worst.sync_state],
          line: [sources.length === 1 ? (sources[0].name ?? sources[0].external_id) : `${sources.length} ${p.items}`, worst.synced_at ? `synced ${ago(worst.synced_at)}` : ""].filter(Boolean).join(" · "),
          panel,
        });
      }
    }
  }

  const todo = rows.filter((r) => r.todo !== null).sort((a, b) => a.todo! - b.todo!);
  const done = rows.filter((r) => r.todo === null);
  const planned = sourcesFor(!!web?.enabled, metaListed).filter((s) => s.status === "planned");

  // On arrival only.
  useEffect(() => {
    const fromHash = () => setTarget(window.location.hash.slice(1) || null);
    if (googleReturned && !googleReturned.error) setTarget("google-ads");
    else if (metaReturned) setTarget("meta-ads");
    else if (shopifyReturned) setTarget("shopify");
    else fromHash();
    window.addEventListener("hashchange", fromHash);
    return () => window.removeEventListener("hashchange", fromHash);
  }, []);
  // Each platform loads on its own, so wait until the wanted row is there.
  useEffect(() => {
    if (!target) return;
    let id = target;
    if (target === "import-status") {
      if (!status) return;
      const bad = status.accounts.find((a) => a.state === "attention") ?? status.accounts[0];
      id = bad?.platform === "meta_ads" ? "meta-ads" : "google-ads";
    }
    const row = rows.find((r) => r.id === id);
    if (!row) return;
    if (row.panel) setOpen(row.id);
    setTarget(null);
    requestAnimationFrame(() => document.getElementById(id)?.scrollIntoView({ block: "start" }));
  }, [target, rows, status]);

  const list = (items: PlatformRow[]) => (
    <ul className="platform-list">
      {items.map((r) => (
        <PlatformItem key={r.id} row={r} open={open === r.id} error={error} onToggle={() => toggle(open === r.id ? null : r.id)} />
      ))}
    </ul>
  );

  return (
    <>
      {head}
      <div className="stack">
        <ServerSetupNote conn={conn} />
        <Duplicates workspaceId={workspaceId} conn={conn} busy={busy} act={act} setConn={setConn} />
        {error && !open && (
          <Note tone="bad" icon={<IconAlert />} title="That didn't work">
            {error}
          </Note>
        )}
        {todo.length > 0 && (
          <section className="card" aria-labelledby="next-steps">
            <div className="card-head">
              <h2 id="next-steps">Next steps</h2>
              <span className="small muted">
                {done.length} of {rows.length} connected
              </span>
            </div>
            {list(todo)}
          </section>
        )}
        {done.length > 0 && (
          <section className="card" aria-labelledby="connected-platforms">
            <div className="card-head">
              <h2 id="connected-platforms">Connected</h2>
              {todo.length === 0 && <span className="small muted">Every available platform is connected</span>}
            </div>
            {list(done)}
          </section>
        )}
        {planned.length > 0 && <p className="small muted">Planned, not available yet: {planned.map((s) => s.name).join(", ")}.</p>}
      </div>
    </>
  );
}
