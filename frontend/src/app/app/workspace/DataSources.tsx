"use client";

/*
 * Data sources: "Is my data complete and fresh, and if not, what do I do?"
 * Layout: Status board (dashboard-design skill): overall state first, then one row per
 * account with a coverage bar (requested history vs imported days), colour only on problems.
 */

import { ReactNode, useEffect, useState } from "react";
import { AccountSync, AdConnection, AdPlatform, api, Change, Envelope, GoogleAdsConnection, ShopifyConnection, StoreSales, SummaryRow, SyncStatus, WebSources, WebsiteSummary } from "@/lib/api";
import { ago, daysBetween, fmtDateTime, fmtDay, historyLabel, iso, num, pct } from "@/lib/format";
import { handleError } from "@/lib/session";
import { CONNECTION, HISTORY_STATE, RECENT_STATE, SYNC_STATE } from "@/lib/status";
import { GoogleAdsMark, IconAlert, IconArrowRight, IconBars, IconCart, IconCheckCircle, IconChevronRight, IconClose, IconCursor, IconLink, IconMore, IconPlus, IconRefresh, IconTarget } from "@/components/icons";
import { Popover } from "@/components/Popover";
import { presetRange } from "@/components/RangePicker";
import { METRICS } from "@/lib/metrics";
import { Chip, Note, Progress, Tone } from "@/components/ui";
import { CATEGORY_LABEL, SourceCategory, sourcesFor } from "@/lib/modules";
import { AccountPicker } from "./AccountPicker";
import { ServerSetupNote } from "./Setup";
import { SHOPIFY_STATE, ShopifyCard, ShopifySection } from "./Shopify";
import { GoogleWebSections, WEB_STATE, WebCard } from "./GoogleWeb";
import { MetaAdsCard, MetaAdsSection, metaConnected } from "./MetaAds";
import { MetaAdsMark } from "@/components/icons";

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
          <div className="xsmall muted tabular row" style={{ gap: 6 }}>
            {a.platform === "meta_ads" ? <MetaAdsMark size={12} /> : <GoogleAdsMark size={12} />}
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

export function DataSources({
  workspaceId,
  conn,
  status,
  setConn,
  reloadStatus,
  head,
  returnedNote,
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
  returnedNote?: ReactNode;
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
  const [managing, setManaging] = useState(false);
  // Back from Facebook with no account chosen yet: open the Meta account picker.
  const [metaManaging, setMetaManaging] = useState(
    () => metaReturned === "connected" && !!meta && !meta.accounts.some((a) => a.selected),
  );
  const metaOn = metaConnected(meta) || (meta?.accounts.some((a) => a.selected) ?? false);
  const metaAccounts = meta?.accounts.filter((a) => a.selected).length ?? 0;
  useEffect(() => {
    if (metaReturned === "connected" && meta && !meta.accounts.some((a) => a.selected)) setMetaManaging(true);
  }, [metaReturned, meta]);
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

  const connected = conn.status === "connected" || conn.status === "error";
  const [syncLabel, syncTone] = summary && summary.state !== "none" ? SYNC_STATE[summary.state] : [label, tone];
  const hasStore = (shop?.stores.length ?? 0) > 0;
  const [storeSales, setStoreSales] = useState<StoreSales | null>(null);
  // Reload the card's figures when a store's test-order setting changes.
  const testOrdersKey = shop?.stores.map((s) => s.include_test_orders).join(",") ?? "";
  useEffect(() => {
    if (!hasStore) return;
    // Store orders refresh every 30 minutes, so the card's 30 days run to today.
    const start = new Date();
    start.setDate(start.getDate() - 29);
    const isoDay = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
    api.sales(workspaceId, isoDay(start), isoDay(new Date()), 1).then(setStoreSales).catch(() => setStoreSales(null));
  }, [workspaceId, hasStore, testOrdersKey]);
  const shopState = hasStore ? SHOPIFY_STATE[shop!.stores[0].sync_state] : null;
  const webOn = web?.enabled ? web.sources : [];
  const gaSources = webOn.filter((s) => s.product === "analytics");
  const scSources = webOn.filter((s) => s.product === "search_console");
  const [site, setSite] = useState<WebsiteSummary | null>(null);
  const webKey = web?.sources.map((s) => `${s.id}:${s.days}`).join(",") ?? "";
  useEffect(() => {
    if (!webKey) return;
    const r = presetRange("last30");
    api.website(workspaceId, r.start, r.end, 1).then(setSite).catch(() => setSite(null));
  }, [workspaceId, webKey]);
  const ga = site?.analytics.properties[0];
  const sc = site?.search.sites[0];
  const webState = (list: typeof gaSources) => {
    if (!list.length) return null;
    const worst = list.find((s) => s.sync_state !== "up_to_date") ?? list[0];
    const [l, t] = WEB_STATE[worst.sync_state];
    return { label: l, tone: t, connected: list.some((s) => s.status === "connected") };
  };
  const connectedCount = (connected ? 1 : 0) + (metaConnected(meta) ? 1 : 0) + (hasStore ? 1 : 0) + (gaSources.length ? 1 : 0) + (scSources.length ? 1 : 0);

  return (
    <>
      {head}
      <div className="stack">
        <ConnectBanner />
        {returnedNote}
        <ServerSetupNote conn={conn} />
        {overall}
        <Duplicates workspaceId={workspaceId} conn={conn} busy={busy} act={act} setConn={setConn} />
        {error && (
          <Note tone="bad" icon={<IconAlert />} title="That didn't work">
            {error}
          </Note>
        )}

        <div className="integ-top">
          <section className="card">
            <div className="card-head">
              <h2>Connected integrations ({connectedCount})</h2>
              {connected && (
                <Chip tone={syncTone} dot>
                  {summary?.state === "up_to_date" ? "All systems syncing" : syncLabel}
                </Chip>
              )}
            </div>
            <div className="card-body">
              <div className="connected-grid">
                <GoogleAdsCard
                  workspaceId={workspaceId}
                  conn={conn}
                  label={label}
                  tone={tone}
                  accounts={accounts.filter((a) => a.platform !== "meta_ads").length}
                  busy={busy}
                  onManage={() => setManaging(true)}
                  onSync={() => act(() => reloadStatus(() => api.syncNow(workspaceId)))}
                />
                {meta && metaOn && <MetaAdsCard workspaceId={workspaceId} meta={meta} accounts={metaAccounts} onManage={() => setMetaManaging(true)} />}
                {hasStore && <ShopifyCard workspaceId={workspaceId} shop={shop!} sales={storeSales} />}
                {!hasStore && (
                  <a className="connected-empty small muted" href="#shopify">
                    <IconPlus size={20} />
                    <span>
                      <strong className="ink">Connect Shopify</strong> to see verified sales, profit and total ROAS next to your ad spend.
                    </span>
                  </a>
                )}
                {gaSources.length > 0 && (
                  <WebCard
                    workspaceId={workspaceId}
                    product="analytics"
                    sources={gaSources}
                    figures={[
                      [ga ? num(ga.totals.sessions, 0, { compact: true }) : "—", "Sessions (30d)"],
                      [ga ? num(ga.totals.key_events, 0, { compact: true }) : "—", "Key events"],
                      [ga?.totals.engagement_rate != null ? pct(ga.totals.engagement_rate, 0) : "—", "Engaged"],
                    ]}
                  />
                )}
                {scSources.length > 0 && (
                  <WebCard
                    workspaceId={workspaceId}
                    product="search_console"
                    sources={scSources}
                    figures={[
                      [sc ? num(sc.totals.clicks, 0, { compact: true }) : "—", "Clicks (30d)"],
                      [sc ? num(sc.totals.impressions, 0, { compact: true }) : "—", "Impressions"],
                      [sc?.totals.position != null ? sc.totals.position.toFixed(1) : "—", "Avg. position"],
                    ]}
                  />
                )}
                {web?.enabled && (gaSources.length === 0 || scSources.length === 0) && hasStore && (
                  <a className="connected-empty small muted" href={gaSources.length === 0 ? "#analytics" : "#search_console"}>
                    <IconPlus size={20} />
                    <span>
                      <strong className="ink">Connect {gaSources.length === 0 ? "Google Analytics" : "Search Console"}</strong> to see website traffic and organic search next to your ads.
                    </span>
                  </a>
                )}
              </div>
            </div>
          </section>
          <IntegrationHealth
            googleLabel={connected ? syncLabel : label}
            googleTone={connected ? syncTone : tone}
            connected={connected}
            shopify={shopState ? { label: shopState[0], tone: shopState[1], connected: shop!.stores.some((x) => x.status === "connected") } : null}
            ga4={webState(gaSources)}
            searchConsole={webState(scSources)}
            webEnabled={!!web?.enabled}
            meta={meta?.configured || metaOn ? { label: CONNECTION[meta!.status][0], tone: CONNECTION[meta!.status][1], connected: metaConnected(meta) } : null}
            metaEnabled={!!meta?.configured || metaOn}
          />
        </div>

        {shop && <ShopifySection workspaceId={workspaceId} shop={shop} setShop={setShop} busy={busy} act={act} returned={shopifyReturned} />}

        {web?.enabled && <GoogleWebSections workspaceId={workspaceId} web={web} setWeb={setWeb} busy={busy} act={act} returned={webReturned} />}

        <IntegrationCatalog webEnabled={!!web?.enabled} metaEnabled={!!meta?.configured || metaOn} />

        <h2 className="section-title" id="google-ads">
          Google Ads connection
        </h2>
        <section className="card">
          <div className="card-pad" style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
            <span className="icon-sq lg">
              <GoogleAdsMark size={22} />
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

        {meta && (
          <MetaAdsSection
            workspaceId={workspaceId}
            meta={meta}
            setMeta={setMeta}
            managing={metaManaging}
            setManaging={setMetaManaging}
            reloadStatus={() => reloadStatus()}
            busy={busy}
            act={act}
            returned={metaReturned}
          />
        )}

        <section className="card" style={{ overflow: "hidden", scrollMarginTop: 90 }} id="import-status">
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
                              const platform: AdPlatform = a.platform ?? "google_ads";
                              const c = await api.deleteAccountData(workspaceId, a.customer_id, confirm, platform);
                              if (platform === "meta_ads") setMeta(c);
                              else setConn(c);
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
              <span className="xsmall muted">Google Ads API use today (Meta is counted separately)</span>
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

/** Dismissible intro banner (remembered per browser). */
function ConnectBanner() {
  const [hidden, setHidden] = useState(true);
  useEffect(() => setHidden(localStorage.getItem("gm-hide-connect-banner") === "1"), []);
  if (hidden) return null;
  return (
    <section className="hero-banner">
      <span className="hero-icon">
        <IconLink size={26} />
      </span>
      <div className="grow">
        <h2>Connect your tools</h2>
        <p className="ink-2">Bring your ads, store, analytics and SEO data together in one place. Google Ads, Meta Ads, Shopify, Google Analytics and Search Console work today; the others are on the way.</p>
      </div>
      <div className="hero-art" aria-hidden="true">
        <span className="hero-tile t1">
          <GoogleAdsMark size={26} />
        </span>
        <span className="hero-tile t2">
          <IconCart size={22} />
        </span>
        <span className="hero-tile t3">
          <IconBars size={22} />
        </span>
        <span className="hero-hub">
          <IconLink size={24} />
        </span>
      </div>
      <button
        className="btn btn-ghost btn-sm icon-btn hero-close"
        aria-label="Hide this banner"
        onClick={() => {
          localStorage.setItem("gm-hide-connect-banner", "1");
          setHidden(true);
        }}
      >
        <IconClose />
      </button>
    </section>
  );
}

/** Google Ads summary card: connection state and the last 30 days' key figures. */
function GoogleAdsCard({
  workspaceId,
  conn,
  label,
  tone,
  accounts,
  busy,
  onManage,
  onSync,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  label: string;
  tone: Tone;
  accounts: number;
  busy: boolean;
  onManage: () => void;
  onSync: () => void;
}) {
  const [t, setT] = useState<{ totals: Record<string, Change> | null; currency: string | null } | null>(null);
  const connected = conn.status === "connected" || conn.status === "error";
  useEffect(() => {
    if (!connected) return;
    const r = presetRange("last30");
    api
      .metrics<Envelope<SummaryRow, Record<string, Change>>>(workspaceId, "summary", { start: r.start, end: r.end })
      .then((e) => setT({ totals: e.totals, currency: e.currency }))
      .catch(() => setT({ totals: null, currency: null }));
  }, [workspaceId, connected]);
  const v = (k: "clicks" | "conversions" | "roas") => (t?.totals ? METRICS[k].fmt(t.totals[k]?.current, t.currency) : "—");
  return (
    <div className={`conn-card ${connected ? "" : "off"}`}>
      <div className="conn-card-head">
        <span className="conn-logo">
          <GoogleAdsMark size={28} />
        </span>
        <div className="grow" style={{ minWidth: 0 }}>
          <strong>Google Ads</strong>
          <span className="xsmall muted truncate" style={{ display: "block" }}>
            {accounts ? `${accounts} ad account${accounts === 1 ? "" : "s"}` : "No accounts chosen"}
          </span>
        </div>
        {conn.can_manage && (
          <Popover
            trigger={(open, toggle) => (
              <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label="Google Ads actions">
                <IconMore />
              </button>
            )}
          >
            {(close) => (
              <div style={{ minWidth: 200 }}>
                {connected ? (
                  <>
                    <button className="menu-item" onClick={() => { onManage(); close(); }}>
                      Manage accounts
                    </button>
                    <button className="menu-item" disabled={busy || accounts === 0} onClick={() => { onSync(); close(); }}>
                      <IconRefresh /> Sync now
                    </button>
                  </>
                ) : (
                  <a className="menu-item" href={api.googleAdsConnectUrl(workspaceId)}>
                    {conn.status === "not_connected" ? "Connect" : "Reconnect"}
                  </a>
                )}
                <a className="menu-item" href="#import-status" onClick={close}>
                  Import status
                </a>
              </div>
            )}
          </Popover>
        )}
      </div>
      <div style={{ textAlign: "center" }}>
        <Chip tone={tone} dot>
          {label}
        </Chip>
      </div>
      {connected ? (
        <div className="conn-stats" title="Last 30 days, Google-reported">
          <div>
            <IconCursor />
            <strong className="tabular">{v("clicks")}</strong>
            <span className="xsmall muted">Clicks (30d)</span>
          </div>
          <div>
            <IconTarget />
            <strong className="tabular">{v("conversions")}</strong>
            <span className="xsmall muted">Conversions</span>
          </div>
          <div>
            <IconBars />
            <strong className="tabular">{v("roas")}</strong>
            <span className="xsmall muted">ROAS</span>
          </div>
        </div>
      ) : (
        conn.can_manage && (
          <a className="btn btn-primary btn-block" href={api.googleAdsConnectUrl(workspaceId)} aria-disabled={!conn.configured}>
            {conn.status === "not_connected" ? "Connect Google Ads" : "Reconnect"}
          </a>
        )
      )}
    </div>
  );
}

/** How many sources are connected, and the state of each. */
function IntegrationHealth({
  googleLabel,
  googleTone,
  connected,
  shopify,
  ga4,
  searchConsole,
  webEnabled,
  meta,
  metaEnabled,
}: {
  meta: { label: string; tone: Tone; connected: boolean } | null;
  metaEnabled: boolean;
  googleLabel: string;
  googleTone: Tone;
  connected: boolean;
  shopify: { label: string; tone: Tone; connected: boolean } | null;
  ga4: { label: string; tone: Tone; connected: boolean } | null;
  searchConsole: { label: string; tone: Tone; connected: boolean } | null;
  webEnabled: boolean;
}) {
  const other: Record<string, { state: { label: string; tone: Tone; connected: boolean } | null; anchor: string }> = {
    meta_ads: { state: meta, anchor: "#meta-ads" },
    shopify: { state: shopify, anchor: "#shopify" },
    ga4: { state: ga4, anchor: "#analytics" },
    search_console: { state: searchConsole, anchor: "#search_console" },
  };
  // Planned sources can't be connected yet, so they don't count towards the total.
  const SOURCES = sourcesFor(webEnabled, metaEnabled);
  const total = SOURCES.filter((s) => s.status !== "planned").length;
  const n = (connected ? 1 : 0) + Object.values(other).filter((o) => o.state?.connected).length;
  const r = 52;
  const c = 2 * Math.PI * r;
  return (
    <aside className="card health-card">
      <div className="card-head">
        <h2>Integration health</h2>
      </div>
      <div className="card-body stack" style={{ gap: 14 }}>
        <div className="health-ring">
          <svg width={128} height={128} viewBox="0 0 128 128" role="img" aria-label={`${n} of ${total} integrations connected`}>
            <circle cx={64} cy={64} r={r} fill="none" stroke="var(--soft)" strokeWidth={10} />
            <circle cx={64} cy={64} r={r} fill="none" stroke="var(--c-growth)" strokeWidth={10} strokeLinecap="round" strokeDasharray={`${(n / total) * c} ${c}`} transform="rotate(-90 64 64)" />
          </svg>
          <div>
            <strong>
              {n}/{total}
            </strong>
            <span className="xsmall muted">Connected</span>
          </div>
        </div>
        <ul className="health-list">
          {SOURCES.map((src) => (
            <li key={src.id}>
              {(src.id === "google_ads" && connected) || other[src.id]?.state?.connected ? (
                <IconCheckCircle style={{ color: "var(--c-growth)" }} />
              ) : (
                <span className="ring-dot" />
              )}
              <span className="grow truncate">{src.name}</span>
              {src.id === "google_ads" ? (
                <Chip tone={googleTone}>{googleLabel}</Chip>
              ) : other[src.id] && (src.status !== "planned" || other[src.id].state) ? (
                other[src.id].state ? (
                  <Chip tone={other[src.id].state!.tone}>{other[src.id].state!.label}</Chip>
                ) : (
                  <a className="xsmall" href={other[src.id].anchor}>
                    Connect
                  </a>
                )
              ) : (
                <span className="xsmall muted">Planned</span>
              )}
            </li>
          ))}
        </ul>
        <div className="help-box">
          <strong className="small">Need help?</strong>
          <span className="xsmall muted">See what is imported for each account and retry anything that failed.</span>
          <a className="btn btn-secondary btn-sm" href="#import-status">
            View import status <IconArrowRight />
          </a>
        </div>
      </div>
    </aside>
  );
}

const CAT_COLOR: Record<SourceCategory, string> = {
  ads: "var(--c-conv)",
  commerce: "var(--c-growth)",
  analytics: "var(--c-traffic)",
  crm: "var(--c-spend)",
};

/** Every planned source, filterable by category. Planned ones are labelled and have no buttons. */
function IntegrationCatalog({ webEnabled, metaEnabled }: { webEnabled: boolean; metaEnabled: boolean }) {
  const [cat, setCat] = useState<SourceCategory | "all">("all");
  const cats = Object.keys(CATEGORY_LABEL) as SourceCategory[];
  const items = sourcesFor(webEnabled, metaEnabled).filter((s) => s.status === "planned" && (cat === "all" || s.category === cat));
  return (
    <section className="card">
      <div className="card-head" style={{ flexWrap: "wrap", gap: 10 }}>
        <div>
          <h2>Available integrations</h2>
          <span className="xsmall muted">Planned sources are not available yet and feed no numbers.</span>
        </div>
        <div className="filter-pills" role="group" aria-label="Category">
          {(["all", ...cats] as const).map((c) => (
            <button key={c} type="button" aria-pressed={cat === c} onClick={() => setCat(c)}>
              {c === "all" ? "All" : CATEGORY_LABEL[c]}
            </button>
          ))}
        </div>
      </div>
      <div className="card-body">
        <div className="source-grid">
          {items.map((src) => (
            <div key={src.id} className="source-card">
              <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
                <span className="source-logo" style={{ ["--tint" as string]: CAT_COLOR[src.category] }}>
                  {src.name
                    .split(/\s+/)
                    .slice(0, 2)
                    .map((w) => w[0])
                    .join("")}
                </span>
                <div className="grow" style={{ minWidth: 0 }}>
                  <strong style={{ display: "block" }}>{src.name}</strong>
                  <span className="cat-chip">{CATEGORY_LABEL[src.category]}</span>
                  <span className="small muted" style={{ display: "block", marginTop: 6 }}>
                    {src.provides}
                  </span>
                </div>
              </div>
              <button className="btn btn-secondary btn-sm btn-block" disabled title="Not available yet">
                Planned
              </button>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
