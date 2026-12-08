"use client";

import { useCallback, useEffect, useState } from "react";
import { api, GoogleAdsStatus, Me, NotSignedIn, Organization } from "@/lib/api";

const STATUS_LABEL: Record<GoogleAdsStatus, string> = {
  not_connected: "Google Ads: not connected",
  connected: "Google Ads: connected",
  needs_reconnect: "Google Ads: reconnect needed",
  error: "Google Ads: needs attention",
  disconnected: "Google Ads: disconnected",
};

function NameForm({
  placeholder,
  submitLabel,
  onSubmit,
}: {
  placeholder: string;
  submitLabel: string;
  onSubmit: (name: string) => Promise<void>;
}) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  return (
    <form
      className="inline"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy(true);
        setError(null);
        try {
          await onSubmit(name.trim());
          setName("");
        } catch (err) {
          setError(err instanceof Error ? err.message : "Something went wrong.");
        } finally {
          setBusy(false);
        }
      }}
    >
      <input
        type="text"
        value={name}
        maxLength={120}
        placeholder={placeholder}
        onChange={(e) => setName(e.target.value)}
        aria-label={placeholder}
      />
      <button className="button" type="submit" disabled={busy || !name.trim()}>
        {submitLabel}
      </button>
      {error && <p className="error">{error}</p>}
    </form>
  );
}

function OrganizationCard({ org, onChange }: { org: Organization; onChange: () => Promise<void> }) {
  const canManage = org.role === "owner" || org.role === "admin";
  return (
    <section className="card">
      <h2>
        {org.name} <span className="tag">{org.role}</span>
      </h2>
      <ul className="list">
        {org.workspaces.map((ws) => (
          <li key={ws.id}>
            <a className="link" href={`/app/workspace/?id=${encodeURIComponent(ws.id)}`}>
              {ws.name}
            </a>
            <span className="muted">{STATUS_LABEL[ws.google_ads_status]}</span>
          </li>
        ))}
      </ul>
      {canManage && (
        <NameForm
          placeholder="New workspace name"
          submitLabel="Add workspace"
          onSubmit={async (name) => {
            await api.createWorkspace(org.id, name);
            await onChange();
          }}
        />
      )}
    </section>
  );
}

export default function Dashboard() {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setMe(await api.me());
    } catch (err) {
      if (err instanceof NotSignedIn) {
        window.location.href = "/auth/login";
        return;
      }
      setError(err instanceof Error ? err.message : "Could not load your account.");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (error) return <main><p className="error">{error}</p></main>;
  if (!me) return <main><p className="muted">Loading…</p></main>;

  return (
    <main>
      <header className="bar">
        <div>
          <h1>Your businesses</h1>
          <span className="muted">{me.email}</span>
        </div>
        <a className="link" href="/auth/logout">
          Sign out
        </a>
      </header>

      {me.organizations.length === 0 ? (
        <section className="card">
          <h2>Create your business</h2>
          <p className="muted">
            A business holds one or more workspaces. Each workspace gets its own Google Ads
            connection in the next step.
          </p>
          <NameForm
            placeholder="Business name"
            submitLabel="Create"
            onSubmit={async (name) => {
              await api.createOrganization(name);
              await load();
            }}
          />
        </section>
      ) : (
        me.organizations.map((org) => <OrganizationCard key={org.id} org={org} onChange={load} />)
      )}
    </main>
  );
}
