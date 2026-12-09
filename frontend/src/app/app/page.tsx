"use client";

import { useCallback, useEffect, useState } from "react";
import { api, Me, NotSignedIn, Organization } from "@/lib/api";
import { Pill, Shell } from "@/components/ui";
import { CONNECTION_STATUS } from "./workspace/GoogleAdsCard";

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
      <div className="ws-grid">
        {org.workspaces.map((ws) => {
          const [label, tone] = CONNECTION_STATUS[ws.google_ads_status];
          return (
            <a
              key={ws.id}
              className="ws-card"
              href={`/app/workspace/?id=${encodeURIComponent(ws.id)}`}
            >
              <strong>{ws.name}</strong>
              <span>
                <span className="muted small">Google Ads </span>
                <Pill tone={tone}>{label}</Pill>
              </span>
            </a>
          );
        })}
      </div>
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

  if (error) return <Shell><p className="error">{error}</p></Shell>;
  if (!me) return <Shell><p className="muted">Loading…</p></Shell>;

  return (
    <Shell>
      <header className="bar">
        <div>
          <h1>Your businesses</h1>
          <span className="muted small">Signed in as {me.email}</span>
        </div>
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
    </Shell>
  );
}
