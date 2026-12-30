"use client";

/*
 * Google Analytics 4 and Search Console in Integrations: connect a Google login for
 * each product (read-only), add the properties / sites it can read, and see each
 * one's import state.
 */

import { useEffect, useState } from "react";
import { api, WebAvailable, WebProduct, WebSource, WebSources, WebSyncState } from "@/lib/api";
import { ago, fmtDay, historyLabel, num } from "@/lib/format";
import { IconAlert, IconGlobe, IconMore, IconPlus, IconRefresh, IconSearch } from "@/components/icons";
import { Popover } from "@/components/Popover";
import { Chip, Note, Tone } from "@/components/ui";

export const WEB_STATE: Record<WebSyncState, [string, Tone]> = {
  importing_history: ["Importing history", "busy"],
  refreshing: ["Refreshing", "busy"],
  up_to_date: ["Up to date", "good"],
  needs_attention: ["Needs attention", "warn"],
  needs_reconnect: ["Reconnect needed", "bad"],
  error: ["Needs attention", "warn"],
  disconnected: ["Disconnected", "neutral"],
};

export const PRODUCT: Record<WebProduct, { name: string; item: string; items: string; provides: string; color: string; icon: (size: number) => React.ReactNode }> = {
  analytics: {
    name: "Google Analytics 4",
    item: "property",
    items: "properties",
    provides: "Website sessions, channels, landing pages, key events and GA4 ecommerce revenue.",
    color: "var(--c-traffic)",
    icon: (size) => <IconGlobe size={size} />,
  },
  search_console: {
    name: "Search Console",
    item: "site",
    items: "sites",
    provides: "Organic Google Search clicks, impressions, queries, pages and average position.",
    color: "var(--c-revenue)",
    icon: (size) => <IconSearch size={size} />,
  },
};

export const WEB_RETURN: Record<string, { title: string; text: string; error: boolean }> = {
  connected: { title: "Google login connected", text: "Now add the {items} to import below.", error: false },
  cancelled: { title: "Google sign-in was cancelled", text: "Nothing was changed. Connect again when you are ready.", error: true },
  scope: { title: "Google didn't grant read access", text: "Connect again and tick the box that allows getmatics to view your {name} data.", error: true },
  forbidden: { title: "Only owners, admins and managers can connect", text: "Ask someone who manages this workspace to connect.", error: true },
  failed: { title: "Google did not complete the connection", text: "Please try again in a minute.", error: true },
};

const HISTORY_CHOICES = [1, 3, 6, 12, 16, 24, 36, 48];

function SourceRow({ workspaceId, source, canManage, busy, act, setWeb }: { workspaceId: string; source: WebSource; canManage: boolean; busy: boolean; act: Act; setWeb: (w: WebSources) => void }) {
  const [label, tone] = WEB_STATE[source.sync_state];
  const [confirming, setConfirming] = useState(false);
  const p = PRODUCT[source.product];
  return (
    <div style={{ borderTop: "1px solid var(--line)" }}>
      <div className="status-row">
        <div style={{ minWidth: 0 }}>
          <div className="truncate" style={{ fontWeight: 500 }}>
            {source.name ?? source.external_id}
          </div>
          <div className="xsmall muted truncate">
            {[source.product === "analytics" ? `Property ${source.external_id}` : source.external_id, source.account_name, source.login_email].filter(Boolean).join(" · ")}
          </div>
        </div>
        <div className="small">
          <div className="tabular">
            {num(source.days)} day{source.days === 1 ? "" : "s"}
            {source.first_day ? ` · ${fmtDay(source.first_day, true)} – ${fmtDay(source.last_day, true)}` : ""}
          </div>
          <div className="xsmall muted">
            {historyLabel(source.history_months)} of history{source.history_done ? "" : " (importing)"}
          </div>
        </div>
        <div className="small">
          <div className="tabular">{ago(source.synced_at)}</div>
          <div className="xsmall muted">Recent days every 6 hours</div>
        </div>
        <div className="stack" style={{ gap: 6, justifyItems: "end" }}>
          <Chip tone={tone} dot>
            {label}
          </Chip>
          {canManage && (
            <div className="row" style={{ gap: 6 }}>
              {source.status === "connected" && (
                <button className="btn btn-secondary btn-sm" disabled={busy || source.sync_state === "refreshing"} onClick={() => void act(async () => setWeb(await api.syncWebSource(workspaceId, source.id)))}>
                  <IconRefresh /> Sync now
                </button>
              )}
              <Popover
                trigger={(open, toggle) => (
                  <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label={`${p.name} ${p.item} actions`}>
                    <IconMore />
                  </button>
                )}
              >
                {(close) => (
                  <div style={{ minWidth: 220 }}>
                    <label className="menu-item" style={{ gap: 8 }}>
                      History
                      <select
                        className="select select-sm"
                        aria-label="History to import"
                        value={source.history_months}
                        disabled={busy}
                        onChange={(e) => {
                          const months = Number(e.target.value);
                          close();
                          void act(async () => setWeb(await api.updateWebSource(workspaceId, source.id, months)));
                        }}
                      >
                        {HISTORY_CHOICES.filter((m) => m <= source.max_history_months).map((m) => (
                          <option key={m} value={m}>
                            {historyLabel(m)}
                          </option>
                        ))}
                      </select>
                    </label>
                    <button className="menu-item danger" onClick={() => { setConfirming(true); close(); }}>
                      Remove from workspace…
                    </button>
                  </div>
                )}
              </Popover>
            </div>
          )}
        </div>
      </div>
      {source.last_error && (
        <div style={{ padding: "0 20px 14px" }}>
          <Note tone={source.status === "connected" ? "warn" : "bad"} icon={<IconAlert />} title="Last problem">
            {source.last_error}
          </Note>
        </div>
      )}
      {confirming && (
        <div style={{ padding: "0 20px 16px" }}>
          <Note
            tone="warn"
            icon={<IconAlert />}
            title={`Remove ${source.name ?? source.external_id}?`}
            action={
              <span className="row" style={{ gap: 8 }}>
                <button className="btn btn-secondary btn-sm" onClick={() => setConfirming(false)}>
                  Cancel
                </button>
                <button
                  className="btn btn-sm btn-danger"
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setWeb(await api.removeWebSource(workspaceId, source.id));
                      setConfirming(false);
                    })
                  }
                >
                  Remove
                </button>
              </span>
            }
          >
            Its imported figures are deleted from this workspace. You can add it again at any time and the history is imported again from Google.
          </Note>
        </div>
      )}
    </div>
  );
}

type Act = (fn: () => Promise<void>) => Promise<void>;

function AddSource({ workspaceId, product, busy, act, setWeb, onDone }: { workspaceId: string; product: WebProduct; busy: boolean; act: Act; setWeb: (w: WebSources) => void; onDone: () => void }) {
  const p = PRODUCT[product];
  const [logins, setLogins] = useState<WebAvailable[] | null>(null);
  const [pick, setPick] = useState("");
  const [months, setMonths] = useState(product === "search_console" ? 16 : 12);
  const [loadError, setLoadError] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    api
      .webAvailable(workspaceId, product)
      .then((l) => {
        if (!live) return;
        setLogins(l);
        const first = l.flatMap((x) => x.items.filter((i) => !i.added).map((i) => `${x.login_id}|${i.id}`))[0];
        setPick(first ?? "");
      })
      .catch((e) => live && setLoadError(e instanceof Error ? e.message : "Could not load the list from Google."));
    return () => {
      live = false;
    };
  }, [workspaceId, product]);
  const options = (logins ?? []).flatMap((l) => l.items.map((i) => ({ value: `${l.login_id}|${i.id}`, label: `${i.name ?? i.id}${i.account_name ? ` · ${i.account_name}` : ""}${product === "analytics" ? ` (${i.id})` : ""}`, added: i.added, email: l.email })));
  return (
    <div className="card-pad" style={{ borderTop: "1px solid var(--line)", background: "var(--soft)" }}>
      {loadError && (
        <Note tone="bad" icon={<IconAlert />} title="Could not load the list from Google">
          {loadError}
        </Note>
      )}
      {logins === null && !loadError && <p className="small muted">Asking Google which {p.items} you can read…</p>}
      {logins?.map((l) => l.error && (
        <Note key={l.login_id} tone="warn" icon={<IconAlert />} title={l.email ?? "Google login"}>
          {l.error}
        </Note>
      ))}
      {logins && options.length === 0 && (
        <p className="small muted">
          No {p.items} found for the connected Google login{logins.length === 1 ? "" : "s"}.{" "}
          {product === "analytics" ? "Make sure the login has at least Viewer access to a GA4 property." : "Make sure the login is a verified owner or user of the site in Search Console."}
        </p>
      )}
      {options.length > 0 && (
        <form
          className="row wrap"
          style={{ gap: 8 }}
          onSubmit={(e) => {
            e.preventDefault();
            const [login_id, external_id] = pick.split("|");
            if (!login_id || !external_id) return;
            void act(async () => {
              setWeb(await api.addWebSource(workspaceId, { product, login_id, external_id, history_months: months }));
              onDone();
            });
          }}
        >
          <select className="select" style={{ minWidth: 280, maxWidth: "100%" }} aria-label={`${p.name} ${p.item}`} value={pick} onChange={(e) => setPick(e.target.value)}>
            {options.map((o) => (
              <option key={o.value} value={o.value} disabled={o.added}>
                {o.label}
                {o.added ? " — already added" : ""}
              </option>
            ))}
          </select>
          <select className="select" aria-label="History to import" value={months} onChange={(e) => setMonths(Number(e.target.value))}>
            {HISTORY_CHOICES.filter((m) => m <= (product === "search_console" ? 16 : 48)).map((m) => (
              <option key={m} value={m}>
                {historyLabel(m)} of history
              </option>
            ))}
          </select>
          <button className="btn btn-primary" type="submit" disabled={busy || !pick || options.find((o) => o.value === pick)?.added}>
            Add {p.item}
          </button>
          <button className="btn btn-ghost" type="button" onClick={onDone}>
            Cancel
          </button>
        </form>
      )}
    </div>
  );
}

/** What opens under the Google Analytics or Search Console row. */
export function WebPanel({ workspaceId, product, web, setWeb, busy, act, onClose }: { workspaceId: string; product: WebProduct; web: WebSources; setWeb: (w: WebSources) => void; busy: boolean; act: Act; onClose: () => void }) {
  const p = PRODUCT[product];
  const logins = web.logins.filter((l) => l.product === product);
  const sources = web.sources.filter((s) => s.product === product);
  const signedIn = logins.some((l) => l.status === "connected");
  const [adding, setAdding] = useState(false);
  const none = sources.length === 0;
  return (
    <>
      {signedIn && web.can_manage && (adding || none) && (
        <AddSource workspaceId={workspaceId} product={product} busy={busy} act={act} setWeb={setWeb} onDone={() => (none ? onClose() : setAdding(false))} />
      )}
      {sources.map((s) => (
        <SourceRow key={s.id} workspaceId={workspaceId} source={s} canManage={web.can_manage} busy={busy} act={act} setWeb={setWeb} />
      ))}
      {web.can_manage && !none && !adding && signedIn && (
        <div className="platform-section platform-tools">
          <button className="btn btn-secondary btn-sm" disabled={busy} onClick={() => setAdding(true)}>
            <IconPlus /> Add another {p.item}
          </button>
        </div>
      )}
      {logins.length > 0 && (
        <div className="platform-section" style={{ padding: 0 }}>
          <div className="card-head" style={{ paddingBottom: 6 }}>
            <span className="small" style={{ fontWeight: 500 }}>
              Google logins
            </span>
            {web.can_manage && web.configured && (
              <a className="btn-link small" href={api.webConnectUrl(workspaceId, product)}>
                Add another login
              </a>
            )}
          </div>
          <div className="login-list">
            {logins.map((l) => (
              <div key={l.id} className="login-row">
                <span className="grow truncate small">{l.email ?? "Google account"}</span>
                <Chip tone={l.status === "connected" ? "good" : l.status === "needs_reconnect" ? "bad" : "neutral"} dot>
                  {l.status === "connected" ? "Connected" : l.status === "needs_reconnect" ? "Reconnect needed" : "Disconnected"}
                </Chip>
                {l.can_manage && l.status !== "connected" && (
                  <a className="btn btn-secondary btn-sm" href={api.webConnectUrl(workspaceId, product)}>
                    Reconnect
                  </a>
                )}
                {l.can_manage && l.status === "connected" && (
                  <button className="btn btn-ghost btn-sm" disabled={busy} onClick={() => void act(async () => setWeb(await api.disconnectWebLogin(workspaceId, l.id)))} title="Revoke getmatics' access at Google. Imported figures stay.">
                    Disconnect
                  </button>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
