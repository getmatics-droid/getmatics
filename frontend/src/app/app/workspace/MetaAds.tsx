"use client";

/*
 * Meta Ads (Facebook and Instagram) on the Integrations page: the summary card, the
 * connection section with its Facebook logins, the account picker and, per ad
 * account, the events that count as conversions.
 */

import { useEffect, useState } from "react";
import { AdAccount, AdConnection, api, Change, Envelope, SummaryRow } from "@/lib/api";
import { ago, fmtDay } from "@/lib/format";
import { CONNECTION } from "@/lib/status";
import { METRICS } from "@/lib/metrics";
import { presetRange } from "@/components/RangePicker";
import { Popover } from "@/components/Popover";
import { Chip, Note } from "@/components/ui";
import { IconAlert, IconBars, IconCheckCircle, IconCursor, IconInfo, IconMore, IconRefresh, IconTarget, MetaAdsMark } from "@/components/icons";
import { AccountPicker } from "./AccountPicker";

type Act = (fn: () => Promise<void>) => Promise<void>;

export const META_RETURN: Record<string, { title: string; text: string; error: boolean }> = {
  connected: { title: "Meta Ads connected", text: "Choose the ad accounts to import below.", error: false },
  cancelled: { title: "Facebook sign-in was cancelled", text: "Nothing was changed. Connect again when you are ready.", error: true },
  scope: {
    title: "Ad account access was not granted",
    text: "Connect again and allow access to your ad accounts (ads_read). getmatics only reads reports.",
    error: true,
  },
  forbidden: { title: "Only owners and admins can connect Meta Ads", text: "Ask an owner of this business to connect.", error: true },
  failed: {
    title: "Meta did not complete the connection",
    text: "Please try again in a minute. While the getmatics Meta app is in development, only people added to it as testers can connect.",
    error: true,
  },
};

export function metaConnected(meta: AdConnection | null): boolean {
  return !!meta && (meta.status === "connected" || meta.status === "error");
}

/** Days until a date, rounded down (negative when past). */
function daysUntil(s: string): number {
  return Math.floor((new Date(s).getTime() - Date.now()) / 86_400_000);
}

/** Meta Ads summary card for "Connected integrations": state and the last 30 days. */
export function MetaAdsCard({ workspaceId, meta, accounts, onManage }: { workspaceId: string; meta: AdConnection; accounts: number; onManage: () => void }) {
  const [t, setT] = useState<{ totals: Record<string, Change> | null; currency: string | null } | null>(null);
  const connected = metaConnected(meta);
  const [label, tone] = CONNECTION[meta.status];
  useEffect(() => {
    if (!connected || accounts === 0) return;
    const r = presetRange("last30");
    api
      .metrics<Envelope<SummaryRow, Record<string, Change>>>(workspaceId, "summary", { start: r.start, end: r.end, platform: "meta_ads" })
      .then((e) => setT({ totals: e.totals, currency: e.currency }))
      .catch(() => setT({ totals: null, currency: null }));
  }, [workspaceId, connected, accounts]);
  const v = (k: "clicks" | "conversions" | "roas") => (t?.totals ? METRICS[k].fmt(t.totals[k]?.current, t.currency) : "—");
  return (
    <div className={`conn-card ${connected ? "" : "off"}`}>
      <div className="conn-card-head">
        <span className="conn-logo">
          <MetaAdsMark size={28} />
        </span>
        <div className="grow" style={{ minWidth: 0 }}>
          <strong>Meta Ads</strong>
          <span className="xsmall muted truncate" style={{ display: "block" }}>
            {accounts ? `${accounts} ad account${accounts === 1 ? "" : "s"}` : "No accounts chosen"}
          </span>
        </div>
        {meta.can_manage && (
          <Popover
            trigger={(open, toggle) => (
              <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label="Meta Ads actions">
                <IconMore />
              </button>
            )}
          >
            {(close) => (
              <div style={{ minWidth: 200 }}>
                {connected ? (
                  <button className="menu-item" onClick={() => { onManage(); close(); }}>
                    Manage accounts
                  </button>
                ) : (
                  <a className="menu-item" href={api.metaAdsConnectUrl(workspaceId)}>
                    {meta.status === "not_connected" ? "Connect" : "Reconnect"}
                  </a>
                )}
                <a className="menu-item" href="#meta-ads" onClick={close}>
                  Connection details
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
        <div className="conn-stats" title="Last 30 days, Meta-reported">
          <div>
            <IconCursor />
            <strong className="tabular">{v("clicks")}</strong>
            <span className="xsmall muted">Link clicks (30d)</span>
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
        meta.can_manage && (
          <a className="btn btn-primary btn-block" href={api.metaAdsConnectUrl(workspaceId)} aria-disabled={!meta.configured}>
            {meta.status === "not_connected" ? "Connect Meta Ads" : "Reconnect"}
          </a>
        )
      )}
    </div>
  );
}

/** The organization's Facebook logins, with when each one stops working. */
function MetaLogins({ workspaceId, meta, setMeta, busy, act }: { workspaceId: string; meta: AdConnection; setMeta: (c: AdConnection) => void; busy: boolean; act: Act }) {
  const [confirm, setConfirm] = useState<string | null>(null);
  return (
    <div style={{ borderTop: "1px solid var(--line)" }}>
      <div className="card-head" style={{ paddingBottom: 6 }}>
        <span className="small" style={{ fontWeight: 500 }}>
          Facebook logins <span className="muted" style={{ fontWeight: 400 }}>· shared by every workspace in this organization</span>
        </span>
        {meta.can_manage && meta.configured && (
          <a className="btn-link small" href={api.metaAdsConnectUrl(workspaceId)}>
            Add another login
          </a>
        )}
      </div>
      <div className="login-list">
        {meta.logins.map((l) => {
          const [label, tone] = CONNECTION[l.status];
          const reconnect = l.status === "needs_reconnect" || l.status === "disconnected";
          const left = l.expires_at ? daysUntil(l.expires_at) : null;
          const soon = left !== null && left <= 7 && l.status === "connected";
          return (
            <div className="login-row" key={l.id}>
              <span className="grow truncate">
                <span className="small">{l.google_email ?? "Facebook login"}</span>
                <span className="xsmall muted" style={{ display: "block" }}>
                  {l.connected_at ? `connected ${fmtDay(l.connected_at.slice(0, 10), true)}` : "not connected"}
                  {l.accounts_refreshed_at ? ` · list refreshed ${ago(l.accounts_refreshed_at)}` : ""}
                  {l.expires_at ? ` · access ends ${fmtDay(l.expires_at.slice(0, 10), true)}` : l.status === "connected" ? " · access does not expire" : ""}
                </span>
              </span>
              {soon ? (
                <Chip tone="warn" dot>
                  {left! <= 0 ? "Ends today" : `Ends in ${left} day${left === 1 ? "" : "s"}`}
                </Chip>
              ) : (
                <Chip tone={tone} dot>
                  {label}
                </Chip>
              )}
              {meta.can_manage && (reconnect || soon) && (
                <a className="btn btn-secondary btn-sm" href={api.metaAdsConnectUrl(workspaceId)}>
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
                          setMeta(await api.disconnectGoogleLogin(workspaceId, l.id, "meta_ads"));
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
          Every workspace that uses this login stops importing its Meta accounts. Data already imported stays. Access is removed at Meta.
        </p>
      )}
    </div>
  );
}

/** Which events count as "conversions" for one ad account. */
function ConversionEvents({
  workspaceId,
  meta,
  account,
  setMeta,
  busy,
  act,
}: {
  workspaceId: string;
  meta: AdConnection;
  account: AdAccount;
  setMeta: (c: AdConnection) => void;
  busy: boolean;
  act: Act;
}) {
  const options = meta.conversion_event_options ?? [];
  const current = account.conversion_events ?? options.filter((o) => o.default).map((o) => o.key);
  const [picked, setPicked] = useState<string[]>(current);
  const [saved, setSaved] = useState(false);
  const currentKey = [...current].sort().join(",");
  useEffect(() => setPicked(currentKey ? currentKey.split(",") : []), [currentKey]);
  const changed = [...picked].sort().join(",") !== currentKey;
  return (
    <div className="meta-events">
      <div className="spread" style={{ gap: 10, flexWrap: "wrap" }}>
        <span style={{ minWidth: 0 }}>
          <strong className="small">{account.name ?? account.customer_id}</strong>
          <span className="xsmall muted tabular" style={{ display: "block" }}>
            {[account.customer_id, account.currency_code, account.business_name && `via ${account.business_name}`].filter(Boolean).join(" · ")}
          </span>
        </span>
        {meta.can_manage && changed && (
          <span className="row">
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => setPicked(current)}>
              Undo
            </button>
            <button
              className="btn btn-primary btn-sm"
              disabled={busy || picked.length === 0}
              onClick={() =>
                act(async () => {
                  setMeta(await api.setMetaConversionEvents(workspaceId, account.customer_id, picked));
                  setSaved(true);
                })
              }
            >
              Save and re-import
            </button>
          </span>
        )}
        {saved && !changed && (
          <span className="xsmall good-ink">
            <IconCheckCircle size={14} /> Saved. Its history is importing again.
          </span>
        )}
      </div>
      <div className="filter-pills" role="group" aria-label={`Conversions for ${account.name ?? account.customer_id}`} style={{ flexWrap: "wrap", marginTop: 8 }}>
        {options.map((o) => (
          <button
            key={o.key}
            type="button"
            aria-pressed={picked.includes(o.key)}
            disabled={!meta.can_manage || busy}
            onClick={() => {
              setSaved(false);
              setPicked((p) => (p.includes(o.key) ? p.filter((k) => k !== o.key) : [...p, o.key]));
            }}
          >
            {o.label}
          </button>
        ))}
      </div>
      {changed && picked.length === 0 && <span className="xsmall muted">Pick at least one event.</span>}
    </div>
  );
}

/** "Meta Ads connection" section on the Integrations page. */
export function MetaAdsSection({
  workspaceId,
  meta,
  setMeta,
  managing,
  setManaging,
  reloadStatus,
  busy,
  act,
  returned,
}: {
  workspaceId: string;
  meta: AdConnection;
  setMeta: (c: AdConnection) => void;
  managing: boolean;
  setManaging: (v: boolean) => void;
  reloadStatus: () => Promise<void>;
  busy: boolean;
  act: Act;
  returned?: string | null;
}) {
  const [label, tone] = CONNECTION[meta.status];
  const needsConnect = meta.status === "needs_reconnect" || meta.status === "disconnected" || meta.status === "not_connected";
  const selected = meta.accounts.filter((a) => a.selected);
  const message = returned ? META_RETURN[returned] : undefined;
  const first = meta.logins.find((l) => l.status === "connected") ?? meta.logins[0];
  return (
    <>
      <h2 className="section-title" id="meta-ads" style={{ scrollMarginTop: 90 }}>
        Meta Ads connection
      </h2>
      {message && (
        <Note tone={message.error ? "bad" : "good"} icon={message.error ? <IconAlert /> : <IconCheckCircle />} title={message.title}>
          {message.text}
        </Note>
      )}
      <section className="card">
        <div className="card-pad" style={{ display: "flex", alignItems: "center", gap: 14, flexWrap: "wrap" }}>
          <span className="icon-sq lg">
            <MetaAdsMark size={22} />
          </span>
          <div className="grow" style={{ minWidth: 200 }}>
            <div className="row">
              <h2>Meta Ads</h2>
              <Chip tone={tone} dot>
                {label}
              </Chip>
            </div>
            <div className="small muted">
              {first?.connected_at ? `connected ${fmtDay(first.connected_at.slice(0, 10), true)}` : "Facebook and Instagram ads from your ad accounts and business portfolios"}
              {meta.accounts_refreshed_at ? ` · list refreshed ${ago(meta.accounts_refreshed_at)}` : ""}
            </div>
            <div className="xsmall muted" style={{ marginTop: 2 }}>
              Read-only (ads_read): getmatics reads reports and settings and never changes your ads.
            </div>
          </div>
          {meta.can_manage && (
            <div className="row wrap">
              {needsConnect ? (
                <a className="btn btn-primary" href={api.metaAdsConnectUrl(workspaceId)} aria-disabled={!meta.configured}>
                  {meta.status === "not_connected" ? "Connect with Facebook" : "Reconnect"}
                </a>
              ) : (
                <>
                  <button className="btn btn-secondary" disabled={busy || managing} onClick={() => setManaging(true)}>
                    Manage accounts
                  </button>
                  <button className="btn btn-secondary" disabled={busy} onClick={() => act(async () => setMeta(await api.refreshGoogleAds(workspaceId, "meta_ads")))}>
                    <IconRefresh /> Refresh list
                  </button>
                </>
              )}
            </div>
          )}
        </div>
        {!meta.configured && meta.can_manage && (
          <div style={{ padding: "0 22px 18px" }}>
            <Note tone="neutral" icon={<IconInfo />} title="Not set up on this server yet">
              Add {meta.missing_settings.join(", ")} to the server&apos;s <code>.env</code> and restart the app. See docs/meta-ads-setup.md.
            </Note>
          </div>
        )}
        {meta.configured && meta.status === "not_connected" && (
          <div style={{ padding: "0 22px 18px" }} className="xsmall muted">
            While the getmatics Meta app is in development mode, only people added to it as testers (or with a role on the app) can connect.
          </div>
        )}
        {meta.last_error && (
          <div style={{ padding: "0 22px 18px" }}>
            <Note tone="warn" icon={<IconAlert />} title="Last error from Meta">
              {meta.last_error}
            </Note>
          </div>
        )}
        {meta.logins.length > 0 && <MetaLogins workspaceId={workspaceId} meta={meta} setMeta={setMeta} busy={busy} act={act} />}
        {selected.length > 0 && (meta.conversion_event_options?.length ?? 0) > 0 && (
          <div style={{ borderTop: "1px solid var(--line)" }}>
            <div className="card-head" style={{ paddingBottom: 4 }}>
              <span className="small" style={{ fontWeight: 500 }}>
                What counts as a conversion
              </span>
            </div>
            <p className="xsmall muted" style={{ padding: "0 22px", margin: 0 }}>
              Per ad account. These events make up Conversions, cost per conversion and ROAS; every other tracked event stays in All conversions. Changing them
              re-imports that account&apos;s history.
            </p>
            <div className="stack" style={{ gap: 0, padding: "6px 0 8px" }}>
              {selected.map((a) => (
                <ConversionEvents key={a.customer_id} workspaceId={workspaceId} meta={meta} account={a} setMeta={setMeta} busy={busy} act={act} />
              ))}
            </div>
          </div>
        )}
      </section>
      {managing && (
        <AccountPicker
          workspaceId={workspaceId}
          conn={meta}
          mode="manage"
          onCancel={() => setManaging(false)}
          onSaved={(c) => {
            setMeta(c);
            setManaging(false);
            void reloadStatus();
          }}
        />
      )}
    </>
  );
}
