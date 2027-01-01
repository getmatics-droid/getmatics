"use client";

/*
 * Shopify in Integrations: connect a store (type its address, approve in Shopify),
 * then one row per store with its import state, history and product-cost coverage.
 */

import { useState } from "react";
import { api, ShopifyConnection, ShopifyStore, ShopifySyncState } from "@/lib/api";
import { ago, fmtDay, historyLabel, num } from "@/lib/format";
import { IconAlert, IconMore, IconRefresh } from "@/components/icons";
import { Popover } from "@/components/Popover";
import { Chip, Note, Tone } from "@/components/ui";

export const SHOPIFY_STATE: Record<ShopifySyncState, [string, Tone]> = {
  importing_history: ["Importing history", "busy"],
  refreshing: ["Refreshing", "busy"],
  up_to_date: ["Up to date", "good"],
  needs_attention: ["Needs attention", "warn"],
  needs_reconnect: ["Reconnect needed", "bad"],
  error: ["Needs attention", "warn"],
  disconnected: ["Disconnected", "neutral"],
};

export const SHOPIFY_RETURN: Record<string, { title: string; text: string; error: boolean }> = {
  connected: { title: "Shopify store connected", text: "Its order history is importing now. Sales appear on Overview as soon as it is done.", error: false },
  cancelled: { title: "Shopify approval was cancelled", text: "Nothing was changed. Connect again when you are ready.", error: true },
  address: { title: "That doesn't look like a Shopify store address", text: "Use the store's myshopify.com address (Shopify admin > Settings > Domains), or paste the admin link admin.shopify.com/store/....", error: true },
  not_set_up: {
    title: "This store isn't set up on this server yet",
    text: "Add the Shopify app's keys for this store to the server settings (see the Shopify setup guide), then try again.",
    error: true,
  },
  scope: { title: "Shopify didn't grant the access getmatics needs", text: "Connect again and approve reading orders and products.", error: true },
  forbidden: { title: "Only owners, admins and managers can connect a store", text: "Ask someone who manages this workspace to connect.", error: true },
  other_workspace: { title: "This store is already connected to another workspace", text: "A store belongs to one workspace. Disconnect it there first.", error: true },
  failed: { title: "Shopify did not complete the connection", text: "Please try again in a minute.", error: true },
};

export function storeLabel(s: ShopifyStore): string {
  return s.name ?? s.shop_domain;
}

function costCoverage(s: ShopifyStore): string {
  if (!s.variants) return "No products imported yet";
  const pct = Math.round((s.variants_with_cost / s.variants) * 100);
  return `${pct}% of products have a cost per item`;
}

const HISTORY_CHOICES = [3, 6, 12, 24, 36, 48];

function StoreRow({
  workspaceId,
  store,
  conn,
  busy,
  act,
  setShop,
}: {
  workspaceId: string;
  store: ShopifyStore;
  conn: ShopifyConnection;
  busy: boolean;
  act: (fn: () => Promise<void>) => Promise<void>;
  setShop: (c: ShopifyConnection) => void;
}) {
  const [label, tone] = SHOPIFY_STATE[store.sync_state];
  const [confirming, setConfirming] = useState<"" | "disconnect" | "delete">("");
  const connected = store.status === "connected";
  return (
    <div style={{ borderTop: "1px solid var(--line)" }}>
      <div className="status-row">
        <div style={{ minWidth: 0 }}>
          <div className="truncate" style={{ fontWeight: 500 }}>
            {storeLabel(store)}
          </div>
          <div className="xsmall muted tabular">{[store.shop_domain, store.currency_code, store.time_zone].filter(Boolean).join(" · ")}</div>
        </div>
        <div className="small">
          <div className="tabular">
            {num(store.orders)} order{store.orders === 1 ? "" : "s"}
            {store.first_order ? ` · ${fmtDay(store.first_order, true)} – ${fmtDay(store.last_order, true)}` : ""}
          </div>
          <div className="xsmall muted">
            {store.excluded_orders > 0
              ? `${num(store.excluded_orders)} ${store.include_test_orders ? "cancelled" : "test or cancelled"} order${store.excluded_orders === 1 ? "" : "s"} not counted in sales · `
              : ""}
            {historyLabel(store.history_months)} of history · {costCoverage(store)}
          </div>
        </div>
        <div className="small">
          <div className="tabular">{ago(store.orders_synced_at)}</div>
          <div className="xsmall muted">Orders every 30 min · products daily</div>
        </div>
        <div className="stack" style={{ gap: 6, justifyItems: "end" }}>
          <Chip tone={tone} dot>
            {label}
          </Chip>
          {conn.can_manage && (
            <div className="row" style={{ gap: 6 }}>
              {connected && (
                <button
                  className="btn btn-secondary btn-sm"
                  disabled={busy || store.sync_state === "refreshing" || store.sync_state === "importing_history"}
                  onClick={() => void act(async () => setShop(await api.syncShopifyStore(workspaceId, store.id)))}
                >
                  <IconRefresh /> {store.sync_state === "refreshing" ? "Syncing…" : "Sync now"}
                </button>
              )}
            <Popover
              trigger={(open, toggle) => (
                <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label="Store actions">
                  <IconMore />
                </button>
              )}
            >
              {(close) => (
                <div style={{ minWidth: 220 }}>
                  {connected ? (
                    <>
                      <button className="menu-item" onClick={() => { setConfirming("disconnect"); close(); }}>
                        Disconnect
                      </button>
                    </>
                  ) : (
                    <a className="menu-item" href={api.shopifyConnectUrl(workspaceId, store.shop_domain)}>
                      Reconnect
                    </a>
                  )}
                  {conn.can_delete_data && (
                    <button className="menu-item danger" onClick={() => { setConfirming("delete"); close(); }}>
                      Delete imported data…
                    </button>
                  )}
                </div>
              )}
            </Popover>
            </div>
          )}
        </div>
      </div>
      <div className="sync-lines">
        <div>
          <span className="xsmall muted">Order history</span>
          <Chip tone={store.history_done ? "good" : "busy"}>{store.history_done ? "Complete" : "Importing"}</Chip>
          <span className="xsmall ink-2">
            {store.history_from ? `From ${fmtDay(store.history_from, true)}` : "Starting"}
            {store.customers_count != null ? ` · ${num(store.customers_count)} customers in the store` : ""}
          </span>
          {conn.can_manage && (
            <select
              className="select select-sm"
              aria-label="Order history to import"
              value={store.history_months}
              disabled={busy}
              onChange={(e) => {
                const months = Number(e.target.value);
                void act(async () => setShop(await api.updateShopifyStore(workspaceId, store.id, { history_months: months })));
              }}
            >
              {HISTORY_CHOICES.filter((m) => m <= conn.max_history_months).map((m) => (
                <option key={m} value={m}>
                  {historyLabel(m)}
                </option>
              ))}
            </select>
          )}
        </div>
        <div>
          <span className="xsmall muted">Test orders</span>
          <Chip tone={store.include_test_orders ? "warn" : "neutral"}>{store.include_test_orders ? "Counted" : "Not counted"}</Chip>
          <span className="xsmall ink-2">
            {num(store.test_orders)} test order{store.test_orders === 1 ? "" : "s"} imported.{" "}
            {store.include_test_orders ? "They are included in sales, so figures are not real sales." : "Sales show real orders only."}
          </span>
          {conn.can_manage && (
            <label className="xsmall" style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: busy ? "default" : "pointer" }}>
              <input
                type="checkbox"
                checked={store.include_test_orders}
                disabled={busy}
                onChange={(e) => {
                  const include = e.target.checked;
                  void act(async () => setShop(await api.updateShopifyStore(workspaceId, store.id, { include_test_orders: include })));
                }}
              />
              Include test orders in sales
            </label>
          )}
        </div>
      </div>
      {store.last_error && (
        <div style={{ padding: "0 20px 14px" }}>
          <Note tone={store.status === "connected" ? "warn" : "bad"} icon={<IconAlert />} title={store.status === "connected" ? "Last problem" : "Shopify stopped accepting our access"}>
            {store.last_error}
          </Note>
        </div>
      )}
      {confirming && (
        <div style={{ padding: "0 20px 16px" }}>
          <Note
            tone="warn"
            icon={<IconAlert />}
            title={confirming === "delete" ? `Delete everything imported from ${storeLabel(store)}?` : `Disconnect ${storeLabel(store)}?`}
            action={
              <span className="row" style={{ gap: 8 }}>
                <button className="btn btn-secondary btn-sm" onClick={() => setConfirming("")}>
                  Cancel
                </button>
                <button
                  className={`btn btn-sm ${confirming === "delete" ? "btn-danger" : "btn-primary"}`}
                  disabled={busy}
                  onClick={() =>
                    act(async () => {
                      setShop(await api.disconnectShopifyStore(workspaceId, store.id, confirming === "delete"));
                      setConfirming("");
                    })
                  }
                >
                  {confirming === "delete" ? "Delete data" : "Disconnect"}
                </button>
              </span>
            }
          >
            {confirming === "delete"
              ? "Orders, refunds and products imported from this store are deleted for good, and the store is disconnected."
              : "Imported orders stay available. Nothing new is imported until you connect again."}
          </Note>
        </div>
      )}
    </div>
  );
}

/** What opens under the Shopify row: the stores, and the form that connects one. */
export function ShopifyPanel({
  workspaceId,
  shop,
  setShop,
  busy,
  act,
}: {
  workspaceId: string;
  shop: ShopifyConnection;
  setShop: (c: ShopifyConnection) => void;
  busy: boolean;
  act: (fn: () => Promise<void>) => Promise<void>;
}) {
  const [address, setAddress] = useState("");
  const any = shop.stores.length > 0;
  return (
    <>
      {!shop.configured && shop.can_manage && (
        <div className="platform-section">
          <Note tone="warn" icon={<IconAlert />} title="Connecting Shopify is switched off on this server">
            Missing setting{shop.missing_settings.length === 1 ? "" : "s"}: <strong>{shop.missing_settings.join(", ")}</strong>. Add them to <code>.env</code> (see
            docs/shopify-setup.md), then run <code>docker compose up -d --force-recreate app sync</code> and reload.
          </Note>
        </div>
      )}
      {shop.stores.map((s) => (
        <StoreRow key={s.id} workspaceId={workspaceId} store={s} conn={shop} busy={busy} act={act} setShop={setShop} />
      ))}
      {shop.can_manage && (
        <form
          className="platform-section stack"
          style={{ gap: 8 }}
          onSubmit={(e) => {
            e.preventDefault();
            if (address.trim()) window.location.href = api.shopifyConnectUrl(workspaceId, address.trim());
          }}
        >
          <label className="small" style={{ fontWeight: 500 }} htmlFor="shopify-address">
            {any ? "Connect another store" : "Your store address"}
          </label>
          <div className="row wrap">
            <input
              id="shopify-address"
              className="input"
              style={{ width: 280, maxWidth: "100%" }}
              placeholder="your-store.myshopify.com"
              autoFocus={!any}
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              disabled={!shop.configured}
            />
            <button className={`btn ${any ? "btn-secondary" : "btn-primary"}`} type="submit" disabled={!shop.configured || !address.trim() || busy}>
              {any ? "Connect store" : "Continue to Shopify"}
            </button>
          </div>
          <p className="xsmall muted">
            Find it in Shopify admin under Settings &gt; Domains, or paste the admin link (admin.shopify.com/store/&hellip;). No customer names, emails, phone
            numbers or addresses are imported.
          </p>
        </form>
      )}
    </>
  );
}
