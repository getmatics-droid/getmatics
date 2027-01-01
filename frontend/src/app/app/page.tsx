"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api, Organization, PendingInvitation, ROLE_LABEL } from "@/lib/api";
import { CONNECTION } from "@/lib/status";
import { allWorkspaces, handleError, lastWorkspace, useMe } from "@/lib/session";
import {
  AppShell,
  FullPageLoading,
  PageHead,
  workspaceHref,
} from "@/components/AppShell";
import { IconMail, IconPlus } from "@/components/icons";
import { Chip, initials, Note } from "@/components/ui";
import { AgencyOverview } from "./AgencyOverview";

/** Invitations waiting for the signed-in person (matched by verified email). */
export function PendingInvitations({
  items,
  onDone,
}: {
  items: PendingInvitation[];
  onDone: (workspaceId: string | null) => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  return (
    <div className="stack" style={{ gap: 10 }}>
      {items.map((i) => (
        <div key={i.id} className="card card-pad row wrap" style={{ gap: 14 }}>
          <span className="icon-sq accent">
            <IconMail />
          </span>
          <div className="grow">
            <strong>
              {i.workspace_name
                ? `${i.workspace_name} · ${i.organization_name}`
                : i.organization_name}
            </strong>
            <div className="small muted">
              {i.invited_by ? `${i.invited_by} invited you` : "You are invited"}{" "}
              as {ROLE_LABEL[i.role] ?? i.role}.
            </div>
          </div>
          <button
            className="btn btn-primary btn-sm"
            disabled={busy !== null}
            onClick={async () => {
              setBusy(i.id);
              setError(null);
              try {
                const r = await api.acceptInvitation({ id: i.id });
                onDone(r.workspace_id);
              } catch (err) {
                setError(handleError(err));
                setBusy(null);
              }
            }}
          >
            {busy === i.id ? "Joining…" : "Accept"}
          </button>
        </div>
      ))}
      {error && <span className="error-text">{error}</span>}
    </div>
  );
}

function AddWorkspace({
  org,
  onAdded,
  inline = false,
}: {
  org: Organization;
  onAdded: (id: string) => void;
  inline?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!open && inline) {
    return (
      <button className="btn btn-primary btn-sm" onClick={() => setOpen(true)}>
        <IconPlus />{" "}
        {org.account_type === "agency" ? "Add client" : "Add workspace"}
      </button>
    );
  }
  if (!open) {
    return (
      <button className="ws-tile add" onClick={() => setOpen(true)}>
        <IconPlus />
        <span className="small">
          {org.account_type === "agency" ? "Add client" : "Add workspace"}
        </span>
      </button>
    );
  }
  return (
    <form
      className={inline ? "ws-tile inline-add" : "ws-tile"}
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
        <label htmlFor={`ws-${org.id}`}>
          {org.account_type === "agency" ? "Client name" : "Workspace name"}
        </label>
        <input
          id={`ws-${org.id}`}
          className="input"
          autoFocus
          value={name}
          maxLength={120}
          onChange={(e) => setName(e.target.value)}
          placeholder={
            org.account_type === "agency"
              ? "e.g. Northwind Outdoor"
              : "e.g. EU store"
          }
        />
      </div>
      {error && <span className="error-text">{error}</span>}
      <div className="row">
        <button
          className="btn btn-primary btn-sm"
          disabled={busy || !name.trim()}
        >
          Create
        </button>
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => setOpen(false)}
        >
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function Home() {
  const { me, error } = useMe();
  const [showAll, setShowAll] = useState(false);
  const [toAi, setToAi] = useState(false);
  const [pending, setPending] = useState<PendingInvitation[] | null>(null);

  useEffect(() => {
    const query = new URLSearchParams(window.location.search);
    setShowAll(query.has("all"));
    setToAi(query.get("to") === "ai");
    api
      .pendingInvitations()
      .then(setPending)
      .catch(() => setPending([]));
  }, []);

  useEffect(() => {
    if (!me || pending === null) return;
    if (pending.length > 0) return; // show them first
    if (me.organizations.length === 0) {
      window.location.replace("/app/onboarding/");
      return;
    }
    const unfinished = me.organizations.find(
      (o) => !o.onboarding_complete && o.role === "owner",
    );
    if (unfinished && me.organizations.length === 1) {
      window.location.replace(`/app/onboarding/?org=${unfinished.id}`);
      return;
    }
    const all = allWorkspaces(me);
    // From the website's "Add to Claude or ChatGPT" button: straight to AI connections,
    // in the workspace opened last on this browser.
    if (toAi && all.length > 0) {
      const last = lastWorkspace();
      window.location.replace(workspaceHref((all.find((w) => w.id === last) ?? all[0]).id, "ai"));
      return;
    }
    if (
      all.length === 1 &&
      !new URLSearchParams(window.location.search).has("all")
    ) {
      window.location.replace(workspaceHref(all[0].id));
    }
  }, [me, pending, toAi]);

  const joined = (workspaceId: string | null) => {
    window.location.href = workspaceId
      ? workspaceHref(workspaceId)
      : "/app/?all=1";
  };

  if (error) {
    return (
      <div style={{ padding: 40 }}>
        <Note tone="bad" title="Could not load your account">
          {error}
        </Note>
      </div>
    );
  }
  if (me && pending && pending.length > 0 && me.organizations.length === 0) {
    return (
      <div
        style={{ maxWidth: 640, margin: "64px auto", padding: "0 20px" }}
        className="stack"
      >
        <PageHead title="You have an invitation" />
        <PendingInvitations items={pending} onDone={joined} />
        <a className="small muted" href="/app/onboarding/">
          Or set up your own business instead
        </a>
      </div>
    );
  }
  if (
    !me ||
    pending === null ||
    me.organizations.length === 0 ||
    (!pending.length && allWorkspaces(me).length > 0 && (toAi || (!showAll && allWorkspaces(me).length === 1)))
  )
    return <FullPageLoading />;

  return (
    <AppShell me={me}>
      <PageHead
        title={
          me.organizations.length === 1 &&
          me.organizations[0].account_type === "agency"
            ? "Agency overview"
            : "Workspaces"
        }
      >
        <Link className="btn btn-secondary" href="/app/onboarding/">
          <IconPlus /> New organization
        </Link>
      </PageHead>
      <div className="stack" style={{ gap: 28 }}>
        {pending.length > 0 && (
          <PendingInvitations items={pending} onDone={joined} />
        )}
        {me.organizations.map((org) => {
          const canManage = org.role === "owner" || org.role === "admin";
          return (
            <section key={org.id} className="stack" style={{ gap: 12 }}>
              <div className="row">
                <h2>{org.name}</h2>
                <Chip>{ROLE_LABEL[org.role] ?? org.role}</Chip>
                {org.account_type === "agency" && (
                  <Chip tone="neutral">
                    Agency · {org.workspaces.length} client
                    {org.workspaces.length === 1 ? "" : "s"}
                  </Chip>
                )}
              </div>
              {org.account_type === "agency" || org.workspaces.length > 1 ? (
                <AgencyOverview
                  org={org}
                  addClient={
                    canManage ? (
                      <AddWorkspace
                        org={org}
                        inline
                        onAdded={(id) =>
                          (window.location.href = workspaceHref(id))
                        }
                      />
                    ) : null
                  }
                />
              ) : (
                <div className="ws-grid">
                  {org.workspaces.map((ws) => {
                    const [label, tone] = CONNECTION[ws.google_ads_status];
                    return (
                      <Link
                        key={ws.id}
                        className="ws-tile"
                        href={workspaceHref(ws.id)}
                      >
                        <div className="row">
                          <span className="avatar lg">{initials(ws.name)}</span>
                          <div className="grow">
                            <div
                              className="truncate"
                              style={{ fontWeight: 500, fontSize: 15 }}
                            >
                              {ws.name}
                            </div>
                            <div className="xsmall muted">Google Ads</div>
                          </div>
                        </div>
                        <div className="spread">
                          <Chip tone={tone} dot>
                            {label}
                          </Chip>
                          <span
                            className="small"
                            style={{ color: "var(--accent)" }}
                          >
                            Open →
                          </span>
                        </div>
                      </Link>
                    );
                  })}
                  {canManage && (
                    <AddWorkspace
                      org={org}
                      onAdded={(id) =>
                        (window.location.href = workspaceHref(id))
                      }
                    />
                  )}
                </div>
              )}
            </section>
          );
        })}
      </div>
    </AppShell>
  );
}
