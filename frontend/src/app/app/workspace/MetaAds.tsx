"use client";

/*
 * Meta Ads (Facebook and Instagram) on the Integrations page: what opens under
 * its row, with the account picker, the import status, the Facebook logins and, per ad
 * account, the events that count as conversions.
 */

import { ReactNode, useEffect, useState } from "react";
import { AdAccount, AdConnection, api, SyncStatus } from "@/lib/api";
import { ago, fmtDay } from "@/lib/format";
import { CONNECTION } from "@/lib/status";
import { Chip, Note } from "@/components/ui";
import { IconAlert, IconCheckCircle, IconInfo, IconRefresh } from "@/components/icons";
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

/** Days until a date, rounded down (negative when past). */
function daysUntil(s: string): number {
  return Math.floor((new Date(s).getTime() - Date.now()) / 86_400_000);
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

/** What opens under the Meta Ads row on the Integrations page. */
export function MetaAdsPanel({
  workspaceId,
  meta,
  setMeta,
  reloadStatus,
  imports,
  busy,
  act,
  onClose,
}: {
  workspaceId: string;
  meta: AdConnection;
  setMeta: (c: AdConnection) => void;
  reloadStatus: (fn?: () => Promise<SyncStatus>) => Promise<void>;
  /** The import state of each Meta ad account. */
  imports: ReactNode;
  busy: boolean;
  act: Act;
  onClose: () => void;
}) {
  const [managing, setManaging] = useState(false);
  const connected = meta.status === "connected" || meta.status === "error";
  const selected = meta.accounts.filter((a) => a.selected);
  const none = selected.length === 0;
  return (
    <>
      {!meta.configured && meta.can_manage && (
        <div className="platform-section">
          <Note tone="neutral" icon={<IconInfo />} title="Not set up on this server yet">
            Add {meta.missing_settings.join(", ")} to the server&apos;s <code>.env</code> and restart the app. See docs/meta-ads-setup.md.
          </Note>
        </div>
      )}
      {meta.last_error && (
        <div className="platform-section">
          <Note tone="warn" icon={<IconAlert />} title="Last error from Meta">
            {meta.last_error}
          </Note>
        </div>
      )}
      {connected && meta.can_manage && (managing || none) ? (
        <div className="platform-section">
          <AccountPicker
            workspaceId={workspaceId}
            conn={meta}
            mode="manage"
            onCancel={() => (none ? onClose() : setManaging(false))}
            onSaved={(c) => {
              setMeta(c);
              setManaging(false);
              void reloadStatus();
            }}
          />
        </div>
      ) : (
        connected &&
        meta.can_manage && (
          <div className="platform-section platform-tools">
            <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => setManaging(true)}>
              Choose accounts
            </button>
            <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => act(() => reloadStatus(() => api.syncNow(workspaceId)))}>
              <IconRefresh /> Sync now
            </button>
          </div>
        )
      )}
      {imports}
      {selected.length > 0 && (meta.conversion_event_options?.length ?? 0) > 0 && (
        <div className="platform-section" style={{ padding: 0 }}>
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
      {meta.logins.length > 0 && <MetaLogins workspaceId={workspaceId} meta={meta} setMeta={setMeta} busy={busy} act={act} />}
    </>
  );
}
