"use client";

/*
 * Install link landing: Shopify sends someone who installs the getmatics app here
 * (through /integrations/shopify/install, which checked Shopify's signature). They pick
 * the workspace the store belongs to; the usual connect flow does the rest.
 */

import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, NotSignedIn, Workspace } from "@/lib/api";
import { Brand, FullPageLoading } from "@/components/AppShell";
import { IconAlert, IconCart } from "@/components/icons";
import { Note } from "@/components/ui";

function ConnectStore() {
  const shop = useSearchParams().get("shop") ?? "";
  const [workspaces, setWorkspaces] = useState<Workspace[] | null>(null);
  const [pick, setPick] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .me()
      .then((me) => {
        const ws = me.organizations.flatMap((o) => o.workspaces).filter((w) => w.capabilities.includes("manage") && !w.archived_at);
        setWorkspaces(ws);
        if (ws.length) setPick(ws[0].id);
      })
      .catch((err) => {
        if (err instanceof NotSignedIn) {
          window.location.replace(`/auth/login?next=${encodeURIComponent(`/app/shopify/?shop=${encodeURIComponent(shop)}`)}`);
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load your workspaces.");
      });
  }, [shop]);

  if (!workspaces && !error) return <FullPageLoading />;
  return (
    <div style={{ maxWidth: 560, margin: "64px auto", padding: "0 20px" }} className="stack">
      <Brand />
      <section className="card">
        <div className="card-pad stack" style={{ gap: 14 }}>
          <div className="row" style={{ gap: 12 }}>
            <span className="icon-sq lg" style={{ color: "var(--c-growth)" }}>
              <IconCart size={22} />
            </span>
            <div>
              <h1 style={{ fontSize: 20, margin: 0 }}>Connect {shop || "your Shopify store"}</h1>
              <div className="small muted">Choose the workspace this store belongs to.</div>
            </div>
          </div>
          {error && (
            <Note tone="bad" icon={<IconAlert />} title="Something went wrong">
              {error}
            </Note>
          )}
          {workspaces && workspaces.length === 0 && (
            <Note tone="warn" icon={<IconAlert />} title="No workspace you can manage">
              Create a business in getmatics first, or ask an owner to invite you as a manager.
            </Note>
          )}
          {workspaces && workspaces.length > 0 && (
            <>
              <select className="select" style={{ maxWidth: "100%" }} aria-label="Workspace" value={pick} onChange={(e) => setPick(e.target.value)}>
                {workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name}
                  </option>
                ))}
              </select>
              <a className="btn btn-primary" href={shop && pick ? api.shopifyConnectUrl(pick, shop) : undefined} aria-disabled={!shop || !pick}>
                Continue to Shopify
              </a>
            </>
          )}
        </div>
      </section>
    </div>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <ConnectStore />
    </Suspense>
  );
}
