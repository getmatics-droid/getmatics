"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { api, GoogleAdsConnection, SyncStatus, Workspace } from "@/lib/api";
import { ago } from "@/lib/format";
import { handleError, useMe } from "@/lib/session";
import { AppShell, FullPageLoading, PageHead, Tab, TABS, visibleTabs, workspaceHref } from "@/components/AppShell";
import { IconAlert, IconCheckCircle } from "@/components/icons";
import { presetRange, Preset, Range, RangePicker } from "@/components/RangePicker";
import { AccountFilter, Note } from "@/components/ui";
import { NeedsConnectionState, ReconnectState, StaleState } from "@/components/states";

const STALE_AFTER_MS = 30 * 3600 * 1000;
import { AiConnections } from "./AiConnections";
import { CampaignsView } from "./CampaignsView";
import { Dashboard } from "./Dashboard";
import { InsightsView } from "./Insights";
import { DataSources } from "./DataSources";
import { ReportsPanel } from "./ReportsPanel";
import { SettingsView } from "./Settings";
import { AccountsStep, ConnectStep, ImportStep, RETURN_MESSAGES } from "./Setup";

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
  const requested = params.get("tab") ?? (returnedParam ? "data" : "");
  const urlTab: Tab = (LEGACY[requested] ?? (TABS.some((t) => t.id === requested) ? requested : "dashboard")) as Tab;
  const returned = params.get("google_ads_error") ?? params.get("google_ads");
  const setup = params.get("setup");

  const { me, error: meError } = useMe();
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [conn, setConn] = useState<GoogleAdsConnection | null>(null);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const range = useMemo(() => readRange(params), [params]);
  const account = params.get("account") ?? "";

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
  const setAccount = (a: string) => navigate({ account: a || null });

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
  }, [id, loadStatus]);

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

  // ---------- onboarding: connect -> choose accounts -> first import ----------
  // Only people who can manage the workspace are walked through setup; everyone
  // else, and anyone who chose "Skip for now", sees the app with a short note.
  const anySelected = conn.accounts.some((a) => a.selected);
  const skipped = setup === "skip" || (typeof window !== "undefined" && sessionStorage.getItem(`gm-skip-connect-${workspace.id}`) === "1");
  if (conn.status === "not_connected" && !anySelected && conn.can_manage && !skipped) {
    return <ConnectStep me={me} workspace={workspace} conn={conn} returned={returned} />;
  }
  if ((conn.status === "connected" || conn.status === "error") && !anySelected && conn.can_manage) {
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
  if (setup === "import") return <ImportStep me={me} workspace={workspace} />;

  // ---------- the app ----------
  // A tab this role may not open (e.g. Integrations for a client viewer) falls back to Overview.
  const tab: Tab = visibleTabs(workspace).some((t) => t.id === urlTab) ? urlTab : "dashboard";
  const accounts = status?.accounts ?? [];
  // One source of truth (GET /sync summary): the toolbar, dashboard and Data sources agree.
  const importing = status?.summary.importing ?? false;
  const needsAttention = conn.status === "needs_reconnect" || conn.status === "error" || status?.summary.state === "attention";
  const lastSync = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
  const usesRange = tab === "dashboard" || tab === "insights" || tab === "campaigns" || tab === "reports";

  const toolbar = usesRange ? (
    <>
      <span className="pill-btn pill-static" title={lastSync ? `Last import ${new Date(lastSync).toLocaleString()}` : "Not imported yet"}>
        <span className={`live-dot ${needsAttention ? "stale" : importing ? "" : lastSync ? "" : "off"}`} />
        {importing ? "Importing" : `Updated ${ago(lastSync)}`}
      </span>
      <AccountFilter
        accounts={accounts.map((a) => ({ id: a.customer_id, name: a.name, currency: a.currency_code }))}
        value={account}
        onChange={setAccount}
      />
      <RangePicker value={range} onChange={setRange} />
    </>
  ) : null;
  const title = TABS.find((t) => t.id === tab)!.label;
  const head = (
    <PageHead title={title} crumbs={workspace.name}>
      {toolbar}
    </PageHead>
  );

  const connectHref = api.googleAdsConnectUrl(workspace.id);
  const canManage = conn.can_manage;
  const notConnectedNote =
    tab !== "data" && tab !== "settings" && conn.status === "not_connected" ? (
      <div style={{ marginBottom: 16 }}>
        <NeedsConnectionState href={connectHref} canManage={canManage} />
      </div>
    ) : null;

  const reconnectNote =
    tab !== "data" && conn.status === "needs_reconnect" ? (
      <div style={{ marginBottom: 16 }}>
        <ReconnectState href={connectHref} canManage={canManage} since={lastSync} />
      </div>
    ) : null;

  // Stale: connected, nothing importing, but the newest import is older than 30 hours.
  const staleNote =
    tab !== "data" && tab !== "settings" && conn.status === "connected" && !importing && lastSync && Date.now() - new Date(lastSync).getTime() > STALE_AFTER_MS ? (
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
  const returnedNote = message ? (
    <Note tone={message.error ? "bad" : "good"} icon={message.error ? <IconAlert /> : <IconCheckCircle />} title={message.error ? message.title : "Google Ads reconnected"}>
      {message.error ? message.text : "Data refreshes on the next sync."}
    </Note>
  ) : null;

  return (
    <AppShell me={me} workspace={workspace} tab={tab} attention={{ data: needsAttention }} wide={tab === "dashboard" || tab === "insights" || tab === "campaigns"}>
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
      {notConnectedNote}
      {reconnectNote}
      {staleNote}
      {tab === "dashboard" && (
        <Dashboard workspaceId={workspace.id} range={range} setRange={setRange} account={account} setAccount={setAccount} head={head} importing={importing} canEditGoals={workspace.capabilities.includes("manage")} />
      )}
      {tab === "insights" && (
        <InsightsView workspaceId={workspace.id} range={range} setRange={setRange} account={account} setAccount={setAccount} head={head} importing={importing} />
      )}
      {tab === "campaigns" && <CampaignsView workspaceId={workspace.id} range={range} account={account} head={head} />}
      {tab === "reports" && <ReportsPanel workspaceId={workspace.id} range={range} account={account} accounts={accounts} head={head} />}
      {tab === "data" && (
        <DataSources workspaceId={workspace.id} conn={conn} status={status} setConn={setConn} reloadStatus={loadStatus} head={head} returnedNote={returnedNote} isAdmin={workspace.role === "owner" || workspace.role === "admin"} />
      )}
      {tab === "ai" && <AiConnections workspaceId={workspace.id} head={head} />}
      {tab === "settings" && <SettingsView me={me} workspace={workspace} accounts={accounts} head={head} />}
    </AppShell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <WorkspacePage />
    </Suspense>
  );
}
