"use client";

/*
 * Settings: the workspace's business goals (what insights judge against) and its details.
 * A target that is not set shows "Not set", never zero.
 */

import { FormEvent, ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { AccountType, api, Me, ROLE_LABEL, Targets, Workspace } from "@/lib/api";
import { handleError } from "@/lib/session";
import { money } from "@/lib/format";
import { workspaceHref } from "@/components/AppShell";
import { Chip, Note, Segmented } from "@/components/ui";
import { fromForm, ProfileFields, toForm } from "@/components/ProfileFields";
import { IconCheckCircle } from "@/components/icons";
import { TargetsCard } from "./Targets";
import { TeamCard } from "./Team";

type SettingsView = "goals" | "profile" | "team" | "organization";

function Saved({ msg }: { msg: { ok: boolean; text: string } | null }) {
  if (!msg) return null;
  return (
    <span className="small" style={msg.ok ? undefined : { color: "var(--down)" }}>
      {msg.ok && <IconCheckCircle size={14} />} {msg.text}
    </span>
  );
}

function ProfileCard({ workspace, onSaved }: { workspace: Workspace; onSaved: (w: Workspace) => void }) {
  const canEdit = workspace.capabilities.includes("manage");
  const [name, setName] = useState(workspace.name);
  const [form, setForm] = useState(() => toForm(workspace));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const w = await api.updateWorkspace(workspace.id, { name: name.trim(), ...fromForm(form) });
      onSaved(w);
      setMsg({ ok: true, text: "Saved." });
    } catch (err) {
      setMsg({ ok: false, text: handleError(err) ?? "Could not save." });
    } finally {
      setBusy(false);
    }
  };
  return (
    <form className="stack" style={{ gap: 14 }} onSubmit={save}>
      <div className="field" style={{ maxWidth: 420 }}>
        <label htmlFor="ws-name">Name</label>
        <input id="ws-name" className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} disabled={!canEdit} />
      </div>
      <ProfileFields value={form} onChange={setForm} disabled={!canEdit} idPrefix="set" />
      <div className="row wrap" style={{ gap: 10 }}>
        {canEdit ? (
          <button className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>
            {busy ? "Saving…" : "Save profile"}
          </button>
        ) : (
          <Chip tone="neutral">Only managers, admins and owners can edit the profile</Chip>
        )}
        <Saved msg={msg} />
      </div>
    </form>
  );
}

function OrganizationCard({ me, orgId }: { me: Me; orgId: string }) {
  const org = me.organizations.find((o) => o.id === orgId)!;
  const [name, setName] = useState(org.name);
  const [type, setType] = useState<AccountType>(org.account_type);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  return (
    <form
      className="stack"
      style={{ gap: 14 }}
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setMsg(null);
        try {
          await api.updateOrganization(org.id, { name: name.trim(), account_type: type });
          setMsg({ ok: true, text: "Saved. Reload to see new labels everywhere." });
        } catch (err) {
          setMsg({ ok: false, text: handleError(err) ?? "Could not save." });
        } finally {
          setBusy(false);
        }
      }}
    >
      <div className="profile-grid">
        <div className="field">
          <label htmlFor="org-name">Organization name</label>
          <input id="org-name" className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="org-type">Account type</label>
          <select id="org-type" className="input" value={type} onChange={(e) => setType(e.target.value as AccountType)}>
            <option value="business">My own business</option>
            <option value="agency">I manage clients (agency)</option>
          </select>
          <span className="hint">Agencies see each workspace as a client. Data and access do not change.</span>
        </div>
      </div>
      <div className="row wrap" style={{ gap: 10 }}>
        <button className="btn btn-primary btn-sm" disabled={busy || !name.trim()}>
          {busy ? "Saving…" : "Save"}
        </button>
        <Saved msg={msg} />
      </div>
    </form>
  );
}

function Tile({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="card goal-tile">
      <span className="label">{label}</span>
      <span className={`value ${value === null ? "unset" : ""}`}>{value ?? "Not set"}</span>
    </div>
  );
}

function Section({ title, extra, children }: { title: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        {extra}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}

export function SettingsView({
  me,
  workspace: initial,
  accounts,
  head,
}: {
  me: Me;
  workspace: Workspace;
  accounts: { customer_id: string; name: string | null; currency_code: string | null }[];
  head: ReactNode;
}) {
  const [workspace, setWorkspace] = useState(initial);
  const [view, setView] = useState<SettingsView>(() => {
    const v = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("section") : null;
    return (["goals", "profile", "team", "organization"].includes(v ?? "") ? v : "goals") as SettingsView;
  });
  const [t, setT] = useState<Targets | null>(null);
  const [error, setError] = useState<string | null>(null);
  const currencies = [...new Set(accounts.map((a) => a.currency_code).filter(Boolean))] as string[];
  const defaultCurrency = workspace.currency ?? (currencies.length === 1 ? currencies[0] : null);

  useEffect(() => {
    api
      .targets(workspace.id)
      .then(setT)
      .catch((err) => setError(handleError(err, "Could not load business goals.") ?? "Could not load business goals."));
  }, [workspace.id]);

  const org = me.organizations.find((o) => o.id === workspace.organization_id);
  const cur = t?.currency ?? defaultCurrency;
  const n = (v: number | string | null | undefined) => (v === null || v === undefined || v === "" ? null : Number(v));
  const roas = n(t?.target_roas);
  const cpa = n(t?.target_cpa);
  const budget = n(t?.monthly_budget);

  const isAdmin = org && (org.role === "owner" || org.role === "admin");
  const views: { value: SettingsView; label: string }[] = [
    { value: "goals", label: "Goals" },
    { value: "profile", label: org?.account_type === "agency" ? "Client profile" : "Business profile" },
    ...(workspace.capabilities.includes("view_team") ? [{ value: "team" as SettingsView, label: "Team" }] : []),
    ...(isAdmin ? [{ value: "organization" as SettingsView, label: "Organization" }] : []),
  ];

  return (
    <div className="stack" style={{ gap: 16 }}>
      {head}
      <div className="insight-tabs">
        <Segmented<SettingsView> label="Settings section" value={view} onChange={setView} options={views} />
      </div>

      {view === "goals" && (
        <>
          <p className="small muted">
            Insights judge campaigns against these goals. Without them, campaigns are compared with the account&apos;s own average. See them at work on{" "}
            <Link href={workspaceHref(workspace.id, "insights")}>Insights</Link>.
          </p>
          {error && <Note tone="bad" title="Business goals">{error}</Note>}
          {t && (
            <div className="goal-tiles">
              <Tile label="Target ROAS" value={roas === null ? null : `${roas.toFixed(roas % 1 ? 2 : 1)}×`} />
              <Tile label="Target cost per conversion" value={cpa === null ? null : money(cpa, cur)} />
              <Tile label="Monthly ad budget" value={budget === null ? null : money(budget, cur)} />
            </div>
          )}
          <Section title="Objective and targets" extra={<span className="xsmall muted">Editable per workspace</span>}>
            <TargetsCard workspaceId={workspace.id} currency={defaultCurrency} onSaved={setT} />
          </Section>
        </>
      )}

      {view === "profile" && (
        <>
          <Section title={org?.account_type === "agency" ? "Client profile" : "Business profile"} extra={<span className="xsmall muted">Optional; used to pick the right metrics</span>}>
            <ProfileCard workspace={workspace} onSaved={setWorkspace} />
          </Section>
          <Section title="Details">
            <dl className="details">
              <dt>Organization</dt>
              <dd>{org?.name ?? "—"}</dd>
              <dt>Your role</dt>
              <dd>{workspace.role ? ROLE_LABEL[workspace.role] : "—"}</dd>
              <dt>Ad accounts</dt>
              <dd>
                {accounts.length
                  ? accounts.map((a) => `${a.name ?? a.customer_id} (${a.currency_code ?? "currency unknown"})`).join(", ")
                  : "None selected yet"}
                {workspace.capabilities.includes("view_integrations") && (
                  <>
                    {" "}
                    · <Link href={workspaceHref(workspace.id, "data")}>Manage in Integrations</Link>
                  </>
                )}
              </dd>
              <dt>Workspace ID</dt>
              <dd className="mono xsmall">{workspace.id}</dd>
            </dl>
          </Section>
        </>
      )}

      {view === "team" && (
        <Section title="Team" extra={<span className="xsmall muted">Who can see {workspace.name}</span>}>
          <TeamCard workspace={workspace} org={org} />
        </Section>
      )}

      {view === "organization" && isAdmin && (
        <Section title="Organization">
          <OrganizationCard me={me} orgId={org.id} />
        </Section>
      )}
    </div>
  );
}
