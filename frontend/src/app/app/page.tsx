"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Organization } from "@/lib/api";
import { CONNECTION } from "@/lib/status";
import { allWorkspaces, handleError, useMe } from "@/lib/session";
import { AppShell, FullPageLoading, PageHead, workspaceHref } from "@/components/AppShell";
import { IconPlus } from "@/components/icons";
import { Chip, initials, Note } from "@/components/ui";

function AddWorkspace({ org, onAdded }: { org: Organization; onAdded: (id: string) => void }) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open) {
    return (
      <button className="ws-tile add" onClick={() => setOpen(true)}>
        <IconPlus />
        <span className="small">Add workspace</span>
      </button>
    );
  }
  return (
    <form
      className="ws-tile"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!name.trim()) return;
        setBusy(true);
        try {
          const ws = await api.createWorkspace(org.id, name.trim());
          onAdded(ws.id);
        } catch (err) {
          setError(handleError(err));
          setBusy(false);
        }
      }}
    >
      <div className="field">
        <label htmlFor={`ws-${org.id}`}>Workspace name</label>
        <input id={`ws-${org.id}`} className="input" autoFocus value={name} maxLength={120} onChange={(e) => setName(e.target.value)} placeholder="e.g. EU store" />
      </div>
      {error && <span className="error-text">{error}</span>}
      <div className="row">
        <button className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>
          Create
        </button>
        <button type="button" className="btn btn-ghost btn-sm" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function Home() {
  const { me, error } = useMe();
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    setShowAll(new URLSearchParams(window.location.search).has("all"));
  }, []);

  useEffect(() => {
    if (!me) return;
    if (me.organizations.length === 0) {
      window.location.replace("/app/onboarding/");
      return;
    }
    const all = allWorkspaces(me);
    if (all.length === 1 && !new URLSearchParams(window.location.search).has("all")) {
      window.location.replace(workspaceHref(all[0].id));
    }
  }, [me]);

  if (error) {
    return (
      <div style={{ padding: 40 }}>
        <Note tone="bad" title="Could not load your account">
          {error}
        </Note>
      </div>
    );
  }
  if (!me || me.organizations.length === 0 || (!showAll && allWorkspaces(me).length === 1)) return <FullPageLoading />;

  return (
    <AppShell me={me}>
      <PageHead title="Workspaces">
        <Link className="btn btn-secondary" href="/app/onboarding/">
          <IconPlus /> New business
        </Link>
      </PageHead>
      <div className="stack" style={{ gap: 28 }}>
        {me.organizations.map((org) => {
          const canManage = org.role === "owner" || org.role === "admin";
          return (
            <section key={org.id} className="stack" style={{ gap: 12 }}>
              <div className="row">
                <h2>{org.name}</h2>
                <Chip>{org.role}</Chip>
              </div>
              <div className="ws-grid">
                {org.workspaces.map((ws) => {
                  const [label, tone] = CONNECTION[ws.google_ads_status];
                  return (
                    <Link key={ws.id} className="ws-tile" href={workspaceHref(ws.id)}>
                      <div className="row">
                        <span className="avatar lg">{initials(ws.name)}</span>
                        <div className="grow">
                          <div className="truncate" style={{ fontWeight: 500, fontSize: 15 }}>
                            {ws.name}
                          </div>
                          <div className="xsmall muted">Google Ads</div>
                        </div>
                      </div>
                      <div className="spread">
                        <Chip tone={tone} dot>
                          {label}
                        </Chip>
                        <span className="small" style={{ color: "var(--accent)" }}>
                          Open →
                        </span>
                      </div>
                    </Link>
                  );
                })}
                {canManage && <AddWorkspace org={org} onAdded={(id) => (window.location.href = workspaceHref(id))} />}
              </div>
            </section>
          );
        })}
      </div>
    </AppShell>
  );
}
