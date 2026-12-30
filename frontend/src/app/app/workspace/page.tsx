"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AdConnection, api, GoogleAdsConnection, ShopifyConnection, SyncStatus, WebSources, Workspace } from "@/lib/api";
import { ago } from "@/lib/format";
import { handleError, useMe } from "@/lib/session";
import { AppShell, FullPageLoading, PageHead, Tab, TABS, visibleTabs, workspaceHref } from "@/components/AppShell";
import { GoogleAdsMark, IconAlert, MetaAdsMark } from "@/components/icons";
import { presetRange, Preset, Range, RangePicker } from "@/components/RangePicker";
import { AccountFilter, Note } from "@/components/ui";
import { ProCard } from "@/components/ProGate";
import { firstFreeDay, planValue, PlanProvider } from "@/lib/plan";
import { NeedsConnectionState, ReconnectManyState, ReconnectState, StaleState } from "@/components/states";

const STALE_AFTER_MS = 30 * 3600 * 1000;
import { Chat } from "./Chat";
import { AiConnections, AiSources } from "./AiConnections";
import { Advertising } from "./Advertising";
import { ADV_LEVELS, AdvLevel, settingsSection } from "@/lib/modules";
import { Compare, COMPARE_LABEL } from "@/lib/periods";
import { Dashboard } from "./Dashboard";
import { InsightsView } from "./Insights";
import { DataSources } from "./DataSources";
import { ReportsPanel } from "./ReportsPanel";
import { SettingsView } from "./Settings";
import { SalesView } from "./Sales";
import { WebsiteView } from "./Website";
import { AccountsStep, ConnectStep, ImportStep, RETURN_MESSAGES, skipStoreKey, StoreStep } from "./Setup";

// Old links (?tab=overview / performance) keep working.
const LEGACY: Record<string, Tab> = { overview: "data", performance: "dashboard", goals: "settings" };

function readRange(params: URLSearchParams): Range {
  const p = params.get("range") as Preset | null;
  const start = params.get("start");
  const end = params.get("end");
  if (p === "custom" && start && end && /^\d{4}-\d{2}-\d{2}$/.test(start) && /^\d{4}-\d{2}-\d{2}$/.test(end)) {
    return { preset: "custom", start, end };
  }
  return presetRange(p ?? "last30");
}

function WorkspacePage() {
  const params = useSearchParams();
  const router = useRouter();
  const id = params.get("id");
  const returnedParam = params.get("google_ads_error") ?? params.get("google_ads");
  const shopifyReturned = params.get("shopify_error") ?? params.get("shopify");
  const webReturned = params.get("google_web");
  const metaReturned = params.get("meta_ads_error") ?? params.get("meta_ads");
  const requested = params.get("tab") ?? (returnedParam || shopifyReturned || webReturned || metaReturned ? "data" : "");
  const urlTab: Tab = (LEGACY[requested] ?? (TABS.some((t) => t.id === requested) ? requested : "dashboard")) as Tab;
  const returned = params.get("google_ads_error") ?? params.get("google_ads");
  const setup = params.get("setup");

  const { me, error: meError } = useMe();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [conn, setConn] = useState<GoogleAdsConnection | null>(null);
  const [shop, setShop] = useState<ShopifyConnection | null>(null);
  const [meta, setMeta] = useState<AdConnection | null>(null);
  const [shopLoaded, setShopLoaded] = useState(false);
  const [web, setWeb] = useState<WebSources | null>(null);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Until the workspace is loaded nothing is asked for.
  const plan = workspace ? (workspace.plan ?? { name: "off", full: true }) : null;
  const full = workspace?.plan?.full !== false;
  const range = useMemo(() => {
    const r = readRange(params);
    return !full && r.start < firstFreeDay() ? presetRange("last30") : r;
  }, [params, full]);
  const account = params.get("account") ?? "";
  const platformParam = params.get("platform") ?? "";
  const compare: Compare = full && params.get("compare") === "year" ? "year" : "previous";
  const levelParam = params.get("level") as AdvLevel | null;
  const level: AdvLevel = ADV_LEVELS.some((l) => l.id === levelParam) ? levelParam! : "campaigns";
  const campaign = params.get("campaign") ?? "";
  // Products and asset groups only appear when the workspace has that data at all.
  const [available, setAvailable] = useState<AdvLevel[]>([]);
  const [settingsHead, setSettingsHead] = useState<{ title: string; crumb?: string; subtitle?: string } | null>(null);

  const navigate = useCallback(
    (patch: Record<string, string | null>) => {
      const next = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(patch)) {
        if (v === null || v === "") next.delete(k);
        else next.set(k, v);
      }
      router.replace(`/app/workspace/?${next.toString()}`, { scroll: false });
    },
    [params, router],
  );

  const setRange = (r: Range) =>
    navigate(r.preset === "custom" ? { range: "custom", start: r.start, end: r.end } : { range: r.preset === "last30" ? null : r.preset, start: null, end: null });
  const setAccount = (a: string) => navigate({ account: a || null, campaign: null });
  const setPlatform = (p: string) => navigate({ platform: p || null, account: null, campaign: null });
  const setCompare = (c: Compare) => navigate({ compare: c === "previous" ? null : c });
  const setCampaign = (c: string) => navigate({ campaign: c || null });

  const loadStatus = useCallback(
    async (fn?: () => Promise<SyncStatus>) => {
      if (!id) return;
      try {
        setStatus(await (fn ?? (() => api.syncStatus(id)))());
      } catch (err) {
        handleError(err);
      }
    },
    [id],
  );

  useEffect(() => {
    if (!id) return;
    Promise.all([api.workspace(id), api.googleAds(id)])
      .then(([w, c]) => {
        setWorkspace(w);
        setConn(c);
      })
      .catch((err) => setError(handleError(err, "Could not load this workspace.")));
    void loadStatus();
    api
      .shopify(id)
      .then(setShop)
      .catch(() => setShop(null))
      .finally(() => setShopLoaded(true));
    api
      .webSources(id)
      .then(setWeb)
      .catch(() => setWeb(null));
    api
      .metaAds(id)
      .then(setMeta)
      .catch(() => setMeta(null));
  }, [id, loadStatus]);

  // Someone may have removed our access at Google or Meta, which neither tells us: ask on
  // arrival and on coming back to this tab, and show the result right away.
  useEffect(() => {
    if (!id) return;
    let stopped = false;
    const check = async () => {
      if (document.visibilityState !== "visible") return;
      try {
        await api.checkConnections(id);
        const [c, m, w, st] = await Promise.all([
          api.googleAds(id),
          api.metaAds(id).catch(() => null),
          api.webSources(id).catch(() => null),
          api.shopify(id).catch(() => null),
        ]);
        if (stopped) return;
        // Replace only what changed, so nobody loses choices they are making on the page.
        const states = (items: { id: string; status: string }[]) => items.map((x) => `${x.id}:${x.status}`).join();
        const web = (x: WebSources) => states([...x.logins, ...x.sources]);
        setConn((old) => (old?.status === c.status ? old : c));
        if (m) setMeta((old) => (old?.status === m.status ? old : m));
        if (w) setWeb((old) => (old && web(old) === web(w) ? old : w));
        if (st) setShop((old) => (old && states(old.stores) === states(st.stores) ? old : st));
        void loadStatus();
      } catch {
        // The page keeps showing the last known state.
      }
    };
    void check();
    document.addEventListener("visibilitychange", check);
    return () => {
      stopped = true;
      document.removeEventListener("visibilitychange", check);
    };
  }, [id, loadStatus]);

  // While a Google Analytics / Search Console import runs, refresh its state now and then.
  const webBusy = web?.sources.some((s) => s.sync_state === "importing_history" || s.sync_state === "refreshing") ?? false;
  useEffect(() => {
    if (!id || !webBusy) return;
    const t = setInterval(() => api.webSources(id).then(setWeb).catch(() => undefined), 10000);
    return () => clearInterval(t);
  }, [id, webBusy]);

  // While a store's history is importing, refresh its state now and then.
  const storeBusy = shop?.stores.some((s) => s.sync_state === "importing_history" || s.sync_state === "refreshing") ?? false;
  useEffect(() => {
    if (!id || !storeBusy) return;
    const t = setInterval(() => api.shopify(id).then(setShop).catch(() => undefined), 10000);
    return () => clearInterval(t);
  }, [id, storeBusy]);

  useEffect(() => {
    if (!id || !plan || plan.name === "locked") return;
    const end = new Date();
    const start = plan.full ? new Date(end.getFullYear() - 3, end.getMonth(), 1).toISOString().slice(0, 10) : firstFreeDay();
    const p = { start, end: end.toISOString().slice(0, 10), limit: "1" };
    Promise.all(
      (["products", "asset_groups"] as AdvLevel[]).map((l) =>
        api
          .metrics<{ total_rows?: number }>(id, `rank/${l}`, p)
          .then((e) => ((e.total_rows ?? 0) > 0 ? l : null))
          .catch(() => null),
      ),
    ).then((ls) => setAvailable(ls.filter((l): l is AdvLevel => l !== null)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, plan?.name]);

  const active = status?.accounts.some((a) => a.queued + a.running > 0 || a.state === "importing" || a.state === "waiting") ?? false;
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => void loadStatus(), 8000);
    return () => clearInterval(t);
  }, [active, loadStatus]);

  if (!id) {
    return (
      <div style={{ padding: 40 }}>
        <Note tone="bad" title="No workspace selected">
          <a href="/app/?all=1">Choose a workspace</a>
        </Note>
      </div>
    );
  }
  if (meError || error) {
    return (
      <div style={{ padding: 40, maxWidth: 640 }}>
        <Note tone="bad" icon={<IconAlert />} title="Could not open this workspace" action={<a className="btn btn-secondary btn-sm" href="/app/?all=1">All workspaces</a>}>
          {meError ?? error}
        </Note>
      </div>
    );
  }
  if (!me || !workspace || !conn) return <FullPageLoading />;
  // Google Analytics / Search Console only for people they are switched on for.
  const ws: Workspace = web?.enabled ? { ...workspace, capabilities: [...workspace.capabilities, "website"] } : workspace;

  // ---------- onboarding: Shopify (optional) -> Google Ads -> choose accounts -> first import ----------
  // Only people who can manage the workspace are walked through setup; everyone
  // else, and anyone who chose "Skip for now", sees the app with a short note.
  // Meta Ads in use (connected, or accounts chosen) counts as an ad platform set up.
  const metaInUse = !!meta && (meta.status !== "not_connected" || meta.accounts.some((a) => a.selected));
  const anySelected = conn.accounts.some((a) => a.selected) || (meta?.accounts.some((a) => a.selected) ?? false);
  const skipped = setup === "skip" || (typeof window !== "undefined" && sessionStorage.getItem(`gm-skip-connect-${workspace.id}`) === "1");
  const hasStore = (shop?.stores.length ?? 0) > 0;
  // Someone paying, or whose workspace needs Pro first, is not walked through setup.
  const locked = workspace.plan?.name === "locked";
  const onBilling = urlTab === "settings" && params.get("section") === "billing";
  const inSetup = !locked && !onBilling && conn.status === "not_connected" && !anySelected && !metaInUse && !metaReturned && conn.can_manage && !skipped;
  if (inSetup && !shopLoaded) return <FullPageLoading />;
  const storeSkipped = typeof window !== "undefined" && sessionStorage.getItem(skipStoreKey(workspace.id)) === "1";
  if (inSetup && shop?.configured && !hasStore && !storeSkipped && setup !== "google" && (!shopifyReturned || setup === "store")) {
    return (
      <StoreStep
        me={me}
        workspace={workspace}
        shop={shop}
        returned={params.get("shopify_error")}
        onSkip={() => {
          sessionStorage.setItem(skipStoreKey(workspace.id), "1");
          navigate({ setup: "google", shopify_error: null, shop: null });
        }}
      />
    );
  }
  if (inSetup && ((!hasStore && !shopifyReturned) || setup === "google")) {
    return <ConnectStep me={me} workspace={workspace} conn={conn} meta={meta} returned={returned} storeConnected={params.get("shopify") === "connected"} />;
  }
  if ((conn.status === "connected" || conn.status === "error") && !anySelected && conn.can_manage && !locked && !onBilling) {
    return (
      <AccountsStep
        me={me}
        workspace={workspace}
        conn={conn}
        onSaved={(c) => {
          setConn(c);
          navigate({ setup: "import", google_ads: null, google_ads_error: null });
        }}
      />
    );
  }
  if (setup === "import" && !locked) return <ImportStep me={me} workspace={workspace} />;

  // ---------- the app ----------
  // A tab this role may not open (e.g. Integrations for a client viewer) falls back to Overview.
  const section = settingsSection(me, workspace, params.get("section"));
  const tab: Tab = visibleTabs(ws).some((t) => t.id === urlTab) ? urlTab : "dashboard";
  // The ad platforms with accounts here; the switch shows only when there are two.
  const platforms = new Set((status?.accounts ?? []).map((a) => a.platform ?? "google_ads"));
  const platform = platforms.size > 1 && (platformParam === "google_ads" || platformParam === "meta_ads") ? platformParam : "";
  const accounts = (status?.accounts ?? []).filter((a) => !platform || (a.platform ?? "google_ads") === platform);
  // One source of truth (GET /sync summary): the toolbar, dashboard and Data sources agree.
  const importing = status?.summary.importing ?? false;
  const webLost = web?.enabled ? web.sources.filter((s) => s.status === "needs_reconnect") : [];
  const storeLost = shop?.stores.find((s) => s.status === "needs_reconnect");
  const needsAttention =
    conn.status === "needs_reconnect" || conn.status === "error" || meta?.status === "needs_reconnect" || webLost.length > 0 || !!storeLost || status?.summary.state === "attention";
  const lastSync = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
  const usesRange = tab === "dashboard" || tab === "chat" || tab === "sales" || tab === "website" || tab === "insights" || tab === "campaigns" || tab === "reports";

  const toolbar = usesRange ? (
    <>
      {tab === "sales" && shop && shop.stores.length > 0 && (
        <span className="pill-btn pill-static" title="Shopify orders refresh every 30 minutes">
          <span className={`live-dot ${shop.stores.some((s) => s.status !== "connected") ? "stale" : ""}`} />
          {storeBusy ? "Importing" : `Updated ${ago(shop.stores.map((s) => s.orders_synced_at).filter(Boolean).sort().reverse()[0] ?? null)}`}
        </span>
      )}
      {tab === "website" && web && web.sources.length > 0 && (
        <span className="pill-btn pill-static" title="Google Analytics and Search Console refresh every 6 hours">
          <span className={`live-dot ${web.sources.some((s) => s.status !== "connected") ? "stale" : ""}`} />
          {webBusy ? "Importing" : `Updated ${ago(web.sources.map((s) => s.synced_at).filter(Boolean).sort().reverse()[0] ?? null)}`}
        </span>
      )}
      {tab !== "sales" && tab !== "website" && (importing || !(tab === "dashboard" || tab === "campaigns" || tab === "reports" || tab === "insights") || conn.status === "not_connected") && (
        <span className="pill-btn pill-static" title={lastSync ? `Last import ${new Date(lastSync).toLocaleString()}` : "Not imported yet"}>
          <span className={`live-dot ${needsAttention ? "stale" : importing ? "" : lastSync ? "" : "off"}`} />
          {importing ? "Importing" : `Updated ${ago(lastSync)}`}
        </span>
      )}
      {platforms.size > 1 && (tab === "dashboard" || tab === "campaigns") && (
        <select className="select" aria-label="Ad platform" value={platform} onChange={(e) => setPlatform(e.target.value)}>
          <option value="">All ad platforms</option>
          <option value="google_ads">Google Ads</option>
          <option value="meta_ads">Meta Ads</option>
        </select>
      )}
      {tab !== "sales" && tab !== "website" && (
        <AccountFilter
          accounts={accounts.map((a) => ({ id: a.customer_id, name: a.name, currency: a.currency_code }))}
          value={account}
          onChange={setAccount}
        />
      )}
      <RangePicker value={range} onChange={setRange} />
      {full && (tab === "dashboard" || tab === "campaigns") && (
        <select className="select" aria-label="Compare with" value={compare} onChange={(e) => setCompare(e.target.value as Compare)}>
          <option value="previous">{COMPARE_LABEL.previous}</option>
          <option value="year">{COMPARE_LABEL.year}</option>
        </select>
      )}
    </>
  ) : null;
  const advLevel = ADV_LEVELS.find((l) => l.id === level)!;
  const sh = tab === "settings" ? settingsHead : null;
  const title = sh ? sh.title : tab === "campaigns" ? (platform === "meta_ads" && level === "ad_groups" ? "Ad sets" : advLevel.label) : TABS.find((t) => t.id === tab)!.label;
  const SUBTITLE: Partial<Record<Tab, string>> = {
    dashboard: hasStore ? "Your profit, what to fix first, and how your ads are doing." : "Your advertising performance at a glance.",
    chat: "Ask about your ads, sales and goals, and get insights from this workspace's data.",
    sales: "Verified sales from your Shopify store, next to your ad spend.",
    website: "Website traffic from Google Analytics and organic search from Search Console.",
    insights: "What's working, what's not and what to do next.",
    campaigns: advLevel.description,
    reports: "Download reports, track progress and share figures with your team or clients.",
    data: "Connect the platforms this workspace uses. Access is read-only: getmatics never changes your ads, store or website.",
    ai: "Ask questions in plain English and get answers from this workspace's data.",
    settings: "Manage your workspace, goals, team and connections.",
  };
  const subtitle = sh?.subtitle ?? SUBTITLE[tab];
  const pillTabs = tab === "dashboard" || tab === "campaigns" || tab === "reports" || tab === "insights";
  const pillTitle = lastSync ? `Last import ${new Date(lastSync).toLocaleString()} (${ago(lastSync)})` : "Not imported yet";
  const pillState = (c: GoogleAdsConnection) =>
    c.status === "connected" ? <span className="ok">Connected</span> : <span className="bad">{c.status === "needs_reconnect" ? "Reconnect" : c.status === "disconnected" ? "Disconnected" : "Needs attention"}</span>;
  const connPill = pillTabs ? (
    <>
      {conn.status !== "not_connected" && (
        <a className="conn-pill" href={`${workspaceHref(workspace.id, "data")}#google-ads`} title={pillTitle}>
          <GoogleAdsMark />
          Google Ads · {pillState(conn)}
        </a>
      )}
      {meta && metaInUse && (
        <a className="conn-pill" href={`${workspaceHref(workspace.id, "data")}#meta-ads`} title={pillTitle}>
          <MetaAdsMark />
          Meta Ads · {pillState(meta)}
        </a>
      )}
    </>
  ) : null;
  const head = (
    <PageHead
      title={
        tab === "ai" ? (
          <span className="row" style={{ gap: 10 }}>
            {title} <span className="beta-chip">Beta</span>
          </span>
        ) : (
          title
        )
      }
      crumbs={tab === "campaigns" ? `${workspace.name} / Advertising` : sh?.crumb ? `${workspace.name} / ${sh.crumb}` : workspace.name} subtitle={subtitle}>
      {connPill}
      {toolbar}
    </PageHead>
  );

  const connectHref = api.googleAdsConnectUrl(workspace.id);
  const canManage = conn.can_manage;
  // What an AI app can read here. A source that could not be loaded is unknown, never "not connected".
  const hasWeb = (product: "analytics" | "search_console") => (web ? web.sources.some((s) => s.product === product) : null);
  const aiSources: AiSources = {
    ads: anySelected || (meta ? false : null),
    store: shop ? hasStore : null,
    storeImporting: hasStore && !shop!.stores.some((s) => s.history_done),
    analytics: hasWeb("analytics"),
    search: hasWeb("search_console"),
    webEnabled: web?.enabled ?? true,
  };
  // AI connections works without ads as soon as there is a store or website data to ask about.
  const aiHasData = tab === "ai" && Boolean(aiSources.store || aiSources.analytics || aiSources.search);
  const notConnectedNote =
    !aiHasData && tab !== "data" && tab !== "settings" && tab !== "sales" && tab !== "website" && conn.status === "not_connected" && !metaInUse ? (
      <div style={{ marginBottom: 16 }}>
        <NeedsConnectionState href={connectHref} canManage={canManage} />
      </div>
    ) : null;

  // Every platform this page's figures come from that lost its connection.
  const lost: { source: string; href: string; since: string | null; disconnected?: boolean }[] = [];
  if (tab !== "data") {
    const synced = (p: string) => (status?.accounts ?? []).filter((a) => (a.platform ?? "google_ads") === p).map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
    const usesStore = tab === "dashboard" || tab === "chat" || tab === "sales" || tab === "insights";
    if (tab !== "website") {
      const adsLost = (c: AdConnection | null) => c?.status === "needs_reconnect" || (c?.status === "disconnected" && c.accounts.some((a) => a.selected));
      if (adsLost(conn)) lost.push({ source: "Google Ads", href: connectHref, since: synced("google_ads"), disconnected: conn.status === "disconnected" });
      if (adsLost(meta)) lost.push({ source: "Meta Ads", href: api.metaAdsConnectUrl(workspace.id), since: synced("meta_ads"), disconnected: meta?.status === "disconnected" });
    }
    if (usesStore && storeLost) lost.push({ source: `Shopify (${storeLost.name ?? storeLost.shop_domain})`, href: api.shopifyConnectUrl(workspace.id, storeLost.shop_domain), since: storeLost.orders_synced_at });
    if (tab === "website" || tab === "dashboard") {
      for (const product of ["analytics", "search_console"] as const) {
        const source = webLost.find((s) => s.product === product);
        if (source) lost.push({ source: product === "analytics" ? "Google Analytics" : "Search Console", href: api.webConnectUrl(workspace.id, product), since: source.synced_at });
      }
    }
  }
  // Always one note, however many were lost: several are fixed one by one on Integrations.
  const reconnectNote = lost.length > 0 && (
    <div style={{ marginBottom: 16 }}>
      {lost.length === 1 ? (
        <ReconnectState {...lost[0]} canManage={canManage} />
      ) : (
        <ReconnectManyState sources={lost.map((l) => l.source)} href={workspaceHref(workspace.id, "data")} canManage={canManage} />
      )}
    </div>
  );

  // Stale: connected, nothing importing, but the newest import is older than 30 hours.
  const staleNote =
    tab !== "data" && tab !== "settings" && tab !== "website" && conn.status === "connected" && !importing && lastSync && Date.now() - new Date(lastSync).getTime() > STALE_AFTER_MS ? (
      <div style={{ marginBottom: 16 }}>
        <StaleState
          lastSynced={lastSync}
          action={
            <a className="btn btn-secondary btn-sm" href={workspaceHref(workspace.id, "data")}>
              Data sources
            </a>
          }
        />
      </div>
    ) : null;

  const message = returned ? RETURN_MESSAGES[returned] : undefined;
  const googleReturned = message && {
    error: message.error,
    title: message.error ? message.title : "Google Ads reconnected",
    text: message.error ? message.text : "Data refreshes on the next sync.",
  };

  if (locked && tab !== "settings") {
    return (
      <PlanProvider value={planValue(workspace.id, workspace.plan)}>
        <AppShell me={me} workspace={ws} tab={tab} wide sub={{ level, available, section }}>
          <PageHead title={title} crumbs={workspace.name} />
          <ProCard title={`${workspace.name} needs Pro`}>
            Free covers one workspace per account, and yours is already in use. Everything here is kept, and comes back as soon as this workspace is on Pro.
          </ProCard>
        </AppShell>
      </PlanProvider>
    );
  }

  return (
    <PlanProvider value={planValue(workspace.id, workspace.plan)}>
    <AppShell me={me} workspace={ws} tab={tab} attention={{ data: needsAttention }} wide sub={{ level, available, section }}>
      {workspace.archived_at && (
        <div style={{ marginBottom: 16 }}>
          <Note
            tone="warn"
            icon={<IconAlert />}
            title="This workspace is archived"
            action={
              me.organizations.some((o) => o.id === workspace.organization_id && (o.role === "owner" || o.role === "admin")) ? (
                <button className="btn btn-secondary btn-sm" onClick={async () => setWorkspace(await api.restoreWorkspace(workspace.id))}>
                  Restore
                </button>
              ) : undefined
            }
          >
            Its data is kept, but it no longer syncs and AI apps cannot read it.
          </Note>
        </div>
      )}
      {!onBilling && notConnectedNote}
      {reconnectNote}
      {staleNote}
      {tab === "dashboard" && (
        <Dashboard
          workspaceId={workspace.id}
          range={range}
          setRange={setRange}
          account={account}
          setAccount={setAccount}
          compare={compare}
          campaign={campaign}
          setCampaign={setCampaign}
          head={head}
          importing={importing}
          canEditGoals={workspace.capabilities.includes("manage")}
          platform={platform}
        />
      )}
      {tab === "website" && <WebsiteView workspaceId={workspace.id} range={range} head={head} canManage={workspace.capabilities.includes("manage")} />}
      {tab === "sales" && <SalesView workspaceId={workspace.id} range={range} head={head} canManage={workspace.capabilities.includes("manage")} />}
      {tab === "insights" && (
        <InsightsView workspaceId={workspace.id} range={range} setRange={setRange} account={account} setAccount={setAccount} head={head} importing={importing} />
      )}
      {tab === "campaigns" && (
        <Advertising
          workspaceId={workspace.id}
          range={range}
          setRange={setRange}
          account={account}
          compare={compare}
          level={level}
          available={available}
          campaign={campaign}
          setCampaign={setCampaign}
          head={head}
          canExport={workspace.capabilities.includes("export") && full}
          platform={platform}
        />
      )}
      {tab === "reports" && <ReportsPanel workspaceId={workspace.id} range={range} account={account} accounts={accounts} head={head} canExport={workspace.capabilities.includes("export")} />}
      {tab === "data" && (
        <DataSources
          workspaceId={workspace.id}
          conn={conn}
          status={status}
          setConn={setConn}
          reloadStatus={loadStatus}
          head={head}
          googleReturned={googleReturned}
          isAdmin={workspace.role === "owner" || workspace.role === "admin"}
          shop={shop}
          setShop={setShop}
          shopifyReturned={shopifyReturned}
          web={web}
          setWeb={setWeb}
          webReturned={webReturned}
          meta={meta}
          setMeta={setMeta}
          metaReturned={metaReturned}
        />
      )}
      {tab === "chat" && (
        <Chat
          key={`${me.id}-${workspace.id}`}
          userId={me.id}
          workspaceId={workspace.id}
          range={range}
          account={account}
          accountName={accounts.find((a) => a.customer_id === account)?.name ?? account}
          hasStore={hasStore}
          canConnectAi={workspace.capabilities.includes("ai")}
          head={head}
        />
      )}
      {tab === "ai" && <AiConnections workspaceId={workspace.id} head={head} sources={aiSources} />}
      {tab === "settings" && <SettingsView me={me} workspace={workspace} accounts={accounts} conn={conn} status={status} head={head} setHead={setSettingsHead} section={section} onPlan={(p) => setWorkspace((w) => w && { ...w, plan: p })} />}
    </AppShell>
    </PlanProvider>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <WorkspacePage />
    </Suspense>
  );
}
