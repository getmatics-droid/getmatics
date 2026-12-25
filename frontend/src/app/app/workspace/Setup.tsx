"use client";

import { useEffect, useState } from "react";
import { api, GoogleAdsConnection, Me, ShopifyConnection, SyncStatus, Workspace } from "@/lib/api";
import { fmtDay } from "@/lib/format";
import { workspaceHref } from "@/components/AppShell";
import { OnboardingLayout, StepTitle } from "@/components/Onboarding";
import { IconAlert, IconArrowRight, IconCampaigns, IconCart, IconCheck, IconCheckCircle, IconClock, IconLock, MetaAdsMark } from "@/components/icons";
import { Chip, Note, Progress } from "@/components/ui";
import { SYNC_STATE } from "@/lib/status";
import { AccountPicker } from "./AccountPicker";
import { SHOPIFY_RETURN } from "./Shopify";

/** Remembered per browser session so a skipped store step doesn't come back. */
export const skipStoreKey = (workspaceId: string) => `gm-skip-store-${workspaceId}`;

/** Optional onboarding step: connect a Shopify store, or skip on to Google Ads. */
export function StoreStep({
  me,
  workspace,
  shop,
  returned,
  onSkip,
}: {
  me: Me;
  workspace: Workspace;
  shop: ShopifyConnection;
  returned?: string | null;
  onSkip: () => void;
}) {
  const [address, setAddress] = useState("");
  const message = returned ? SHOPIFY_RETURN[returned] : undefined;
  return (
    <OnboardingLayout me={me} step="store">
      <StepTitle eyebrow={workspace.name} title="Connect your Shopify store">
        Bring in your real sales, orders, products and costs, next to your ad spend. Optional: skip it if you don&apos;t sell
        on Shopify, or connect later from Integrations.
      </StepTitle>
      {message?.error && (
        <Note tone="bad" icon={<IconAlert />} title={message.title}>
          {message.text}
        </Note>
      )}
      <form
        className="card card-pad stack"
        style={{ gap: 20 }}
        onSubmit={(e) => {
          e.preventDefault();
          if (address.trim()) window.location.href = api.shopifyConnectUrl(workspace.id, address.trim(), true);
        }}
      >
        <div className="row" style={{ gap: 14 }}>
          <span className="icon-sq lg accent">
            <IconCart size={20} />
          </span>
          <div className="grow">
            <h2>Shopify</h2>
            <span className="small muted">Orders, refunds, products and their costs, new and returning customers</span>
          </div>
        </div>
        <ul className="checklist">
          <li>
            <IconLock /> Read-only. getmatics never changes your store.
          </li>
          <li>
            <IconCheck /> No customer names, emails, phone numbers or addresses are imported.
          </li>
          <li>
            <IconCheck /> Disconnect at any time from Integrations.
          </li>
        </ul>
        <div className="field">
          <label htmlFor="store-address">Store address</label>
          <input
            id="store-address"
            className="input"
            placeholder="your-store.myshopify.com"
            value={address}
            onChange={(e) => setAddress(e.target.value)}
            autoComplete="off"
          />
          <span className="hint">
            The myshopify.com address (Shopify admin &gt; Settings &gt; Domains), or paste the admin link admin.shopify.com/store/&hellip;
          </span>
        </div>
        <div className="spread">
          <button type="button" className="btn btn-ghost" onClick={onSkip}>
            Skip this step
          </button>
          <button className="btn btn-primary btn-lg" disabled={!address.trim() || !shop.configured}>
            Connect store <IconArrowRight />
          </button>
        </div>
      </form>
    </OnboardingLayout>
  );
}

export const RETURN_MESSAGES: Record<string, { title: string; text: string; error: boolean }> = {
  connected: { title: "Google Ads connected", text: "Choose the accounts to import.", error: false },
  cancelled: { title: "Google sign-in was cancelled", text: "Nothing was changed. Connect again when you are ready.", error: true },
  scope: {
    title: "Google Ads permission was not granted",
    text: "Connect again and tick the box that allows access to Google Ads.",
    error: true,
  },
  forbidden: { title: "Only owners and admins can connect Google Ads", text: "Ask an owner of this business to connect.", error: true },
  failed: { title: "Google did not complete the connection", text: "Please try again in a minute.", error: true },
};

export function ServerSetupNote({ conn }: { conn: GoogleAdsConnection }) {
  if (conn.configured) return null;
  return (
    <Note tone="warn" icon={<IconAlert />} title="Connecting is switched off on this server">
      Missing setting{conn.missing_settings.length === 1 ? "" : "s"}: <strong>{conn.missing_settings.join(", ")}</strong>. Add{" "}
      {conn.missing_settings.length === 1 ? "it" : "them"} to <code>.env</code> next to <code>docker-compose.yml</code>, then run{" "}
      <code>docker compose up -d --force-recreate app</code> and reload.
    </Note>
  );
}

export function ConnectStep({
  me,
  workspace,
  conn,
  meta,
  returned,
  storeConnected,
}: {
  me: Me;
  workspace: Workspace;
  conn: GoogleAdsConnection;
  /** Meta Ads, when this server has a Meta app: offered as another way to start. */
  meta?: GoogleAdsConnection | null;
  returned?: string | null;
  storeConnected?: boolean;
}) {
  const message = returned ? RETURN_MESSAGES[returned] : undefined;
  return (
    <OnboardingLayout me={me} step="connect">
      {storeConnected && (
        <Note tone="good" icon={<IconCheckCircle />} title="Shopify store connected">
          Its orders are importing in the background. Next, connect Google Ads, or skip it.
        </Note>
      )}
      <StepTitle eyebrow={workspace.name} title="Connect Google Ads">
        Sign in with the Google account that can see your ads. If it manages other accounts through a
        manager (MCC) account, they are listed too.
      </StepTitle>
      {message?.error && (
        <Note tone="bad" icon={<IconAlert />} title={message.title}>
          {message.text}
        </Note>
      )}
      <ServerSetupNote conn={conn} />
      <section className="card card-pad stack" style={{ gap: 20 }}>
        <div className="row" style={{ gap: 14 }}>
          <span className="icon-sq lg accent">
            <IconCampaigns size={20} />
          </span>
          <div className="grow">
            <h2>Google Ads</h2>
            <span className="small muted">Campaigns, ad groups, keywords, search terms, products and more</span>
          </div>
        </div>
        <ul className="checklist">
          <li>
            <IconLock /> Read-only. We never change campaigns, budgets or bids.
          </li>
          <li>
            <IconCheck /> You choose which accounts to import in the next step.
          </li>
          <li>
            <IconCheck /> Disconnect at any time; we revoke our access at Google.
          </li>
        </ul>
        {conn.can_manage ? (
          <a
            className="btn btn-primary btn-lg"
            href={api.googleAdsConnectUrl(workspace.id)}
            aria-disabled={!conn.configured}
            style={{ justifySelf: "start" }}
          >
            Continue with Google <IconArrowRight />
          </a>
        ) : (
          <Note icon={<IconLock />} title="Ask a manager or admin to connect">
            Your role in this business can view data but not connect accounts.
          </Note>
        )}
      </section>
      {meta?.configured && meta.can_manage && (
        <section className="card card-pad row wrap" style={{ gap: 14 }}>
          <span className="icon-sq lg">
            <MetaAdsMark size={22} />
          </span>
          <div className="grow" style={{ minWidth: 200 }}>
            <h2>Meta Ads</h2>
            <span className="small muted">Facebook and Instagram ads. Connect it now or later from Integrations, with or without Google Ads.</span>
          </div>
          <a className="btn btn-secondary" href={api.metaAdsConnectUrl(workspace.id)}>
            Continue with Facebook <IconArrowRight />
          </a>
        </section>
      )}
      <a
        className="small muted"
        href={`/app/workspace/?id=${encodeURIComponent(workspace.id)}&setup=skip`}
        onClick={() => sessionStorage.setItem(`gm-skip-connect-${workspace.id}`, "1")}
      >
        Skip for now: look around first and connect later from Integrations
      </a>
    </OnboardingLayout>
  );
}

export function AccountsStep({
  me,
  workspace,
  conn,
  onSaved,
}: {
  me: Me;
  workspace: Workspace;
  conn: GoogleAdsConnection;
  onSaved: (c: GoogleAdsConnection) => void;
}) {
  const none = conn.accounts.filter((a) => a.selectable).length === 0;
  return (
    <OnboardingLayout me={me} step="accounts" wide>
      <StepTitle eyebrow={conn.google_email ? `Connected as ${conn.google_email}` : "Connected"} title="Choose what to import">
        Pick the ad accounts for {workspace.name} and how far back to go. Six months imports in a few
        minutes; longer history keeps importing in the background.
      </StepTitle>
      {conn.last_error && (
        <Note tone="warn" icon={<IconAlert />} title="Google reported a problem">
          {conn.last_error}
        </Note>
      )}
      {none ? (
        <section className="card card-pad stack">
          <h2>No Google Ads accounts found</h2>
          <p className="muted">This Google user cannot see any ad accounts. Connect with the Google account you use for Google Ads.</p>
          <a className="btn btn-primary" style={{ justifySelf: "start" }} href={api.googleAdsConnectUrl(workspace.id)}>
            Connect another Google account
          </a>
        </section>
      ) : (
        <AccountPicker workspaceId={workspace.id} conn={conn} mode="onboarding" onSaved={onSaved} />
      )}
    </OnboardingLayout>
  );
}

const REPORT_STEPS: { title: string; reports: string[] }[] = [
  { title: "Campaigns and daily totals", reports: ["campaign_daily"] },
  { title: "Ad groups, ads and keywords", reports: ["ad_group_daily", "ad_daily", "keyword_daily"] },
  { title: "Search terms and products", reports: ["search_term_daily", "product_daily"] },
  { title: "Devices, countries and hours", reports: ["device_daily", "country_daily", "hour_daily"] },
];

export function ImportStep({ me, workspace }: { me: Me; workspace: Workspace }) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  useEffect(() => {
    let stop = false;
    const tick = () =>
      api
        .syncStatus(workspace.id)
        .then((s) => !stop && setStatus(s))
        .catch(() => undefined);
    void tick();
    const t = setInterval(tick, 4000);
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [workspace.id]);

  const accounts = status?.accounts ?? [];
  const overall = accounts.length ? accounts.reduce((s, a) => s + a.progress, 0) / accounts.length : 0;
  const done = accounts.length > 0 && accounts.every((a) => a.state === "up_to_date");
  const hasData = accounts.some((a) => a.data_to);
  const reportsDone = (names: string[]) =>
    accounts.length > 0 && accounts.every((a) => names.every((n) => a.reports.find((r) => r.report === n)?.last_date));
  const dashboard = workspaceHref(workspace.id, "dashboard");

  return (
    <OnboardingLayout me={me} step="import" wide>
      <StepTitle eyebrow={workspace.name} title={done ? "Your data is ready" : "Importing your data"}>
        {done
          ? "Everything you picked has been imported. From now on it refreshes by itself."
          : "Recent days come first, so the dashboard fills in within minutes. You can leave this page; the import keeps going."}
      </StepTitle>

      <section className="card card-pad stack" style={{ gap: 14 }}>
        <div className="spread">
          <span className="row">
            {done ? <Chip tone="good" dot>Up to date</Chip> : <Chip tone="busy" dot>Importing</Chip>}
            <span className="small muted">
              {accounts.length} account{accounts.length === 1 ? "" : "s"}
            </span>
          </span>
          <span className="tabular" style={{ fontSize: 22, fontWeight: 600, letterSpacing: "-0.02em" }}>
            {Math.round(overall)}%
          </span>
        </div>
        <Progress value={overall} tone={done ? "done" : undefined} large />
        <ul className="checklist" style={{ marginTop: 6 }}>
          {REPORT_STEPS.map((s) => {
            const ok = reportsDone(s.reports);
            return (
              <li key={s.title} style={{ color: ok ? "var(--ink)" : "var(--muted)" }}>
                {ok ? <IconCheck /> : <IconClock style={{ color: "var(--muted)" }} />}
                {s.title}
              </li>
            );
          })}
        </ul>
      </section>

      <section className="card">
        {accounts.map((a) => {
          const [label, tone] = SYNC_STATE[a.state];
          return (
            <div key={a.customer_id} className="acct" style={{ display: "grid", gridTemplateColumns: "minmax(0,1fr) 180px", gap: 16 }}>
              <div className="grow">
                <div className="row">
                  <span className="truncate" style={{ fontWeight: 500 }}>
                    {a.name ?? a.customer_id}
                  </span>
                  <Chip tone={tone} dot>
                    {label}
                  </Chip>
                </div>
                <span className="xsmall muted tabular">
                  {a.data_from ? `${fmtDay(a.data_from, true)} – ${fmtDay(a.data_to, true)}` : "Starting…"} · from {fmtDay(a.target_from, true)}
                </span>
              </div>
              <div className="stack" style={{ gap: 6 }}>
                <span className="xsmall muted tabular" style={{ textAlign: "right" }}>
                  {Math.round(a.progress)}%
                </span>
                <Progress value={a.progress} tone={a.state === "up_to_date" ? "done" : a.state === "attention" ? "warn" : undefined} />
              </div>
            </div>
          );
        })}
        {accounts.length === 0 && (
          <div className="card-pad">
            <span className="muted small">Preparing the import…</span>
          </div>
        )}
      </section>

      <div className="spread">
        <span className="small muted">Refreshes every 6 hours once done.</span>
        <a className={`btn btn-lg ${hasData ? "btn-primary" : "btn-secondary"}`} href={dashboard}>
          Go to dashboard <IconArrowRight />
        </a>
      </div>
    </OnboardingLayout>
  );
}
