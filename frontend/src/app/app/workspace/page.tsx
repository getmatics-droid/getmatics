"use client";

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, NotSignedIn, Workspace } from "@/lib/api";
import { Shell } from "@/components/ui";
import { GoogleAdsCard } from "./GoogleAdsCard";
import { PerformancePanel } from "./PerformancePanel";
import { ReportsPanel } from "./ReportsPanel";
import { SyncCard } from "./SyncCard";

const RETURN_MESSAGES: Record<string, { text: string; error: boolean }> = {
  connected: { text: "Google Ads is connected. Choose the accounts to import below.", error: false },
  cancelled: { text: "Google sign-in was cancelled. Nothing was changed.", error: true },
  scope: {
    text: "Google Ads access was not granted. Connect again and tick the Google Ads permission.",
    error: true,
  },
  forbidden: { text: "Only owners and admins can connect Google Ads.", error: true },
  failed: { text: "Google did not complete the connection. Please try again.", error: true },
};

function WorkspacePage() {
  const params = useSearchParams();
  const id = params.get("id");
  const requested = params.get("tab");
  const tab = requested === "reports" || requested === "performance" ? requested : "overview";
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const returned = params.get("google_ads_error") ?? params.get("google_ads");
  const message = returned ? RETURN_MESSAGES[returned] : undefined;

  useEffect(() => {
    if (!id) return;
    api
      .workspace(id)
      .then(setWorkspace)
      .catch((err) => {
        if (err instanceof NotSignedIn) {
          window.location.href = "/auth/login";
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load the workspace.");
      });
  }, [id]);

  if (!id) return <Shell><p className="error">No workspace selected.</p></Shell>;
  if (error) return <Shell><p className="error">{error}</p></Shell>;
  if (!workspace) return <Shell><p className="muted">Loading…</p></Shell>;

  const href = (t: string) => `/app/workspace/?id=${encodeURIComponent(workspace.id)}&tab=${t}`;
  return (
    <Shell wide={tab !== "overview"}>
      <header className="bar">
        <div>
          <a className="crumb" href="/app/">
            ← Businesses
          </a>
          <h1>{workspace.name}</h1>
        </div>
      </header>
      <nav className="tabs">
        <a className={tab === "overview" ? "active" : ""} href={href("overview")}>
          Overview
        </a>
        <a className={tab === "performance" ? "active" : ""} href={href("performance")}>
          Performance
        </a>
        <a className={tab === "reports" ? "active" : ""} href={href("reports")}>
          Reports
        </a>
      </nav>
      {message && tab === "overview" && (
        <p className={message.error ? "banner error" : "banner notice"}>{message.text}</p>
      )}
      {tab === "overview" ? (
        <>
          <GoogleAdsCard workspaceId={workspace.id} onSaved={() => setRefreshKey((k) => k + 1)} />
          <SyncCard workspaceId={workspace.id} refreshKey={refreshKey} />
        </>
      ) : tab === "performance" ? (
        <PerformancePanel workspaceId={workspace.id} />
      ) : (
        <ReportsPanel workspaceId={workspace.id} />
      )}
    </Shell>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<main><p className="muted">Loading…</p></main>}>
      <WorkspacePage />
    </Suspense>
  );
}
