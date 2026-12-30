"use client";

/*
 * Settings (Dec 2026 redesign): a section list on the left; workspace details, goals, team,
 * connections, data & sync, notifications, billing and organization. Things that do not
 * exist yet (email reports, billing) are labelled "Coming soon" or explained, never faked.
 * A target that is not set shows "Not set", never zero.
 */

import { FormEvent, ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { AccountSync, AccountType, api, GoogleAdsConnection, Me, ROLE_LABEL, SyncStatus, Targets, Workspace } from "@/lib/api";
import { ago, fmtDateTime, fmtDay, historyLabel } from "@/lib/format";
import { SOURCES } from "@/lib/modules";
import { getTheme, setTheme, Theme } from "@/lib/theme";
import { CONNECTION, SYNC_STATE } from "@/lib/status";
import { handleError } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { Chip, Note } from "@/components/ui";
import { fromForm, ProfileFields, toForm } from "@/components/ProfileFields";
import { GoogleAdsMark, IconAlert, IconBell, IconBuilding, IconCalendar, IconCampaigns, IconCard, IconChat, IconCheckCircle, IconDatabase, IconHome, IconLink, IconMail, IconRefresh, IconSpark, IconTarget, IconTrend, IconUsers, IconWallet } from "@/components/icons";
import { TargetsCard } from "./Targets";
import { ConversionMapping, GoalProgressCard } from "./Goals";
import { CostsCard } from "./Costs";
import { TeamCard } from "./Team";
import { ReportBrandingCard } from "./ReportBranding";

type SettingsSection = "workspace" | "goals" | "costs" | "team" | "connections" | "data" | "notifications" | "billing" | "organization";

function Saved({ msg }: { msg: { ok: boolean; text: string } | null }) {
  if (!msg) return null;
  return (
    <span className="small" style={msg.ok ? undefined : { color: "var(--down)" }}>
      {msg.ok && <IconCheckCircle size={14} />} {msg.text}
    </span>
  );
}

function WorkspaceDetails({ workspace, onSaved }: { workspace: Workspace; onSaved: (w: Workspace) => void }) {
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
    <form className="card" onSubmit={save}>
      <div className="card-head">
        <div>
          <h2 className="settings-h">Workspace details</h2>
          <span className="small muted">Name and business profile. Optional fields help pick the right metrics.</span>
        </div>
        <div className="row" style={{ gap: 10 }}>
          <Saved msg={msg} />
          {canEdit && (
            <button className="btn btn-primary" disabled={busy || !name.trim()}>
              {busy ? "Saving…" : "Save changes"}
            </button>
          )}
        </div>
      </div>
      <div className="card-body stack" style={{ gap: 14 }}>
        <div className="profile-grid">
          <div className="field">
            <label htmlFor="ws-name">Workspace name</label>
            <input id="ws-name" className="input" value={name} maxLength={120} onChange={(e) => setName(e.target.value)} disabled={!canEdit} />
          </div>
        </div>
        <ProfileFields value={form} onChange={setForm} disabled={!canEdit} idPrefix="set" />
        {!canEdit && <Chip tone="neutral">Only managers, admins and owners can edit the workspace</Chip>}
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

function Section({ title, sub, extra, children }: { title: string; sub?: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2 className="settings-h">{title}</h2>
          {sub && <span className="small muted">{sub}</span>}
        </div>
        {extra}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}

function Toggle({ on, disabled, label }: { on: boolean; disabled?: boolean; label: string }) {
  return <span className={`toggle ${on ? "on" : ""} ${disabled ? "disabled" : ""}`} role="switch" aria-checked={on} aria-disabled={disabled} aria-label={label} />;
}

function Pref({ icon, title, text, on, soon }: { icon: ReactNode; title: string; text: string; on: boolean; soon?: boolean }) {
  return (
    <div className="pref">
      <span className="pref-icon">{icon}</span>
      <span className="grow">
        <strong className="row" style={{ gap: 8 }}>
          {title} {soon && <Chip>Coming soon</Chip>}
        </strong>
        <span className="small muted">{text}</span>
      </span>
      <Toggle on={on} disabled label={title} />
    </div>
  );
}

function Appearance() {
  const [theme, set] = useState<Theme>("system");
  useEffect(() => set(getTheme()), []);
  const options: { id: Theme; label: string; text: string }[] = [
    { id: "light", label: "Light", text: "Always light" },
    { id: "dark", label: "Dark", text: "Always dark" },
    { id: "system", label: "System", text: "Follows your device" },
  ];
  return (
    <Section title="Appearance" sub="Light or dark mode. Saved in this browser, for you only.">
      <div className="theme-choice" role="group" aria-label="Theme">
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            aria-pressed={theme === o.id}
            onClick={() => {
              setTheme(o.id);
              set(o.id);
            }}
          >
            <span className={`theme-preview ${o.id}`} aria-hidden="true">
              <i />
              <i />
            </span>
            <span>
              <strong style={{ display: "block" }}>{o.label}</strong>
              <span className="xsmall muted">{o.text}</span>
            </span>
          </button>
        ))}
      </div>
    </Section>
  );
}

const SECTIONS: { id: SettingsSection; label: string; sub: string; icon: ReactNode }[] = [
  { id: "workspace", label: "Workspace", sub: "General workspace settings", icon: <IconHome size={20} /> },
  { id: "goals", label: "Business goals", sub: "Targets and what counts as a result", icon: <IconTarget size={20} /> },
  { id: "costs", label: "Your costs", sub: "What profit takes off your sales", icon: <IconWallet size={20} /> },
  { id: "team", label: "Team & Access", sub: "Team members and roles", icon: <IconUsers size={20} /> },
  { id: "connections", label: "Connections", sub: "Your integrated accounts", icon: <IconLink size={20} /> },
  { id: "data", label: "Data & Sync", sub: "Refresh schedule and history", icon: <IconDatabase size={20} /> },
  { id: "notifications", label: "Notifications", sub: "Alerts, reports and updates", icon: <IconBell size={20} /> },
  { id: "billing", label: "Billing & Plan", sub: "Subscription and usage", icon: <IconCard size={20} /> },
  { id: "organization", label: "Organization", sub: "Name, account type and report branding", icon: <IconBuilding size={20} /> },
];

export function SettingsView({
  me,
  workspace: initial,
  accounts,
  conn,
  status,
  head,
  setHead,
}: {
  me: Me;
  workspace: Workspace;
  accounts: AccountSync[];
  conn: GoogleAdsConnection;
  status: SyncStatus | null;
  head: ReactNode;
  setHead?: (section: { title: string; crumb?: string; subtitle?: string }) => void;
}) {
  const [workspace, setWorkspace] = useState(initial);
  const [view, setViewState] = useState<SettingsSection>(() => {
    const v = typeof window !== "undefined" ? new URLSearchParams(window.location.search).get("section") : null;
    const legacy: Record<string, SettingsSection> = { profile: "workspace" };
    const id = legacy[v ?? ""] ?? v;
    return (SECTIONS.some((x) => x.id === id) ? id : "workspace") as SettingsSection;
  });
  const setView = (v: SettingsSection) => {
    setViewState(v);
    const url = new URL(window.location.href);
    url.searchParams.set("section", v);
    window.history.replaceState(null, "", url.toString());
  };
  const [t, setT] = useState<Targets | null>(null);
  const [mapVersion, setMapVersion] = useState(0);
  const [aiCount, setAiCount] = useState<number | null>(null);
  const canEdit = workspace.capabilities.includes("manage");
  const [error, setError] = useState<string | null>(null);
  const currencies = [...new Set(accounts.map((a) => a.currency_code).filter(Boolean))] as string[];
  const defaultCurrency = workspace.currency ?? (currencies.length === 1 ? currencies[0] : null);

  useEffect(() => {
    api
      .targets(workspace.id)
      .then(setT)
      .catch((err) => setError(handleError(err, "Could not load business goals.") ?? "Could not load business goals."));
    if (workspace.capabilities.includes("ai"))
      api
        .aiConnections(workspace.id)
        .then((c) => setAiCount(c.connections.length))
        .catch(() => undefined);
  }, [workspace.id, workspace.capabilities]);

  const org = me.organizations.find((o) => o.id === workspace.organization_id);
  const isAdmin = !!org && (org.role === "owner" || org.role === "admin");
  const canSee = (id: SettingsSection) =>
    id === "team" ? workspace.capabilities.includes("view_team") : id === "connections" || id === "data" ? workspace.capabilities.includes("view_integrations") : id === "organization" ? isAdmin : true;
  const sections = SECTIONS.filter((x) => canSee(x.id));
  const current = canSee(view) ? view : "workspace";
  const sec = SECTIONS.find((x) => x.id === current)!;
  useEffect(
    () =>
      setHead?.(
        current === "workspace"
          ? { title: "Settings" }
          : { title: sec.label, crumb: "Settings", subtitle: current === "team" ? "Manage your team, roles and permissions for this workspace." : sec.sub + "." },
      ),
    [current, sec.label, sec.sub, setHead],
  );

  const lastSync = accounts.map((a) => a.last_synced_at).filter(Boolean).sort().reverse()[0] ?? null;
  const earliest = accounts.map((a) => a.data_from).filter(Boolean).sort()[0] ?? null;
  const [connLabel, connTone] = CONNECTION[conn.status];
  const integrationsHref = workspaceHref(workspace.id, "data");

  return (
    <>
      {head}
      <div className="settings-layout">
        <nav className="card settings-nav" aria-label="Settings sections">
          {sections.map((x) => (
            <button key={x.id} type="button" aria-current={current === x.id ? "page" : undefined} onClick={() => setView(x.id)}>
              {x.icon}
              <span className="grow">
                <strong>{x.label}</strong>
                <span className="xsmall muted">{x.sub}</span>
              </span>
            </button>
          ))}
        </nav>

        <div className="stack" style={{ minWidth: 0 }}>
          {current === "workspace" && (
            <>
              <WorkspaceDetails workspace={workspace} onSaved={setWorkspace} />
              <Section title="Usage" sub="What this workspace uses today. There are no plan limits yet.">
                <div className="usage-grid">
                  <div>
                    <IconLink />
                    <span className="small ink-2">Connected sources</span>
                    <strong className="tabular">
                      {conn.status === "connected" || conn.status === "error" ? 1 : 0} <span className="muted small">of {SOURCES.length} known</span>
                    </strong>
                    <div className="meter">
                      <div style={{ width: `${((conn.status === "connected" || conn.status === "error" ? 1 : 0) / SOURCES.length) * 100}%` }} />
                    </div>
                  </div>
                  <div>
                    <IconCampaigns />
                    <span className="small ink-2">Ad accounts imported</span>
                    <strong className="tabular">{accounts.length}</strong>
                    <span className="xsmall muted">{earliest ? `Data since ${fmtDay(earliest, true)}` : "Nothing imported yet"}</span>
                  </div>
                  <div>
                    <IconChat />
                    <span className="small ink-2">AI apps connected</span>
                    <strong className="tabular">{aiCount ?? "—"}</strong>
                    <span className="xsmall muted">Read-only access</span>
                  </div>
                </div>
              </Section>
              <Section title="Workspace preferences" sub="How getmatics works for this workspace.">
                <div className="pref-grid">
                  <Pref icon={<IconRefresh />} title="Auto data sync" text={`Always on. Last refresh ${ago(lastSync)}.`} on />
                  <Pref icon={<IconTrend />} title="Weekly performance email" text="A summary every Monday." on={false} soon />
                  <Pref icon={<IconCalendar />} title="Monthly report by email" text="Create it on the Reports page today." on={false} soon />
                  <Pref icon={<IconMail />} title="Email alerts" text="Alerts and insights by email." on={false} soon />
                </div>
              </Section>
              <Appearance />
              <Section title="Details">
                <dl className="details">
                  <dt>Organization</dt>
                  <dd>{org?.name ?? "—"}</dd>
                  <dt>Your role</dt>
                  <dd>{workspace.role ? ROLE_LABEL[workspace.role] : "—"}</dd>
                  <dt>Workspace ID</dt>
                  <dd className="mono xsmall">{workspace.id}</dd>
                </dl>
              </Section>
            </>
          )}

          {current === "goals" && (
            <>
              <p className="small muted">
                Goals decide how insights judge campaigns and what the Overview tracks. Without them, campaigns are compared with the account&apos;s own average. See them at work on{" "}
                <Link href={workspaceHref(workspace.id, "insights")}>Insights</Link>.
              </p>
              {error && <Note tone="bad" title="Business goals">{error}</Note>}
              <GoalProgressCard key={`${t?.updated_at ?? ""}-${mapVersion}`} workspaceId={workspace.id} canEdit={canEdit} />
              <Section title="Goal and targets" extra={<span className="xsmall muted">For this {org?.account_type === "agency" ? "client" : "workspace"}</span>}>
                <TargetsCard workspaceId={workspace.id} currency={defaultCurrency} onSaved={setT} />
              </Section>
              {accounts.length > 0 && (
                <Section title="What counts as a result" extra={<span className="xsmall muted">Google Ads conversion actions</span>}>
                  <ConversionMapping workspaceId={workspace.id} onSaved={() => setMapVersion((v) => v + 1)} />
                </Section>
              )}
            </>
          )}

          {current === "costs" && (
            <Section title="Your costs" sub="Everything is optional. Blank costs are left out of profit, and the Overview says so.">
              <CostsCard workspaceId={workspace.id} fallbackCurrency={defaultCurrency} />
            </Section>
          )}

          {current === "team" && <TeamCard workspace={workspace} org={org} />}

          {current === "connections" && (
            <Section title="Connections" sub="Accounts this workspace reads from." extra={<Link className="btn btn-secondary btn-sm" href={integrationsHref}>Open Integrations</Link>}>
              <div className="stack" style={{ gap: 12 }}>
                <div className="pref">
                  <span className="pref-icon">
                    <GoogleAdsMark size={20} />
                  </span>
                  <span className="grow">
                    <strong>Google Ads</strong>
                    <span className="small muted" style={{ display: "block" }}>
                      {accounts.length ? accounts.map((a) => `${a.name ?? a.customer_id} (${a.currency_code ?? "currency unknown"})`).join(", ") : "No ad accounts chosen yet"}
                    </span>
                    {conn.logins.length > 0 && (
                      <span className="xsmall muted" style={{ display: "block" }}>
                        Google login{conn.logins.length === 1 ? "" : "s"}: {conn.logins.map((l) => l.google_email ?? "Google login").join(", ")}
                      </span>
                    )}
                  </span>
                  <Chip tone={connTone} dot>
                    {connLabel}
                  </Chip>
                </div>
                <p className="small muted">
                  {SOURCES.filter((x) => x.status === "planned").length} more sources are planned (TikTok Ads, WooCommerce and others). See the full list on{" "}
                  <Link href={integrationsHref}>Integrations</Link>.
                </p>
              </div>
            </Section>
          )}

          {current === "data" && (
            <>
              <Section title="Refresh schedule" sub="Imports run automatically; there is nothing to switch on.">
                <ul className="schedule">
                  <li>
                    <strong>Last 3 days</strong>
                    <span className="muted">every 6 hours</span>
                  </li>
                  <li>
                    <strong>Last 30 days</strong>
                    <span className="muted">daily</span>
                  </li>
                  <li>
                    <strong>Last 90 days</strong>
                    <span className="muted">weekly, to pick up late conversions</span>
                  </li>
                </ul>
                <p className="small muted" style={{ marginTop: 10 }}>
                  Last refresh {ago(lastSync)}
                  {status?.next_run_at ? ` · next ${fmtDateTime(status.next_run_at)}` : ""}.
                </p>
              </Section>
              <Section title="History by account" extra={<Link className="btn btn-secondary btn-sm" href={`${integrationsHref}#import-status`}>Import status</Link>}>
                {accounts.length === 0 ? (
                  <p className="small muted">No accounts are being imported yet.</p>
                ) : (
                  <div className="table-wrap">
                    <table className="data">
                      <thead>
                        <tr>
                          <th>Account</th>
                          <th>History requested</th>
                          <th>Imported</th>
                          <th>State</th>
                        </tr>
                      </thead>
                      <tbody>
                        {accounts.map((a) => {
                          const [l, tone] = SYNC_STATE[a.state];
                          return (
                            <tr key={a.customer_id}>
                              <td>
                                {a.name ?? a.customer_id}
                                <span className="cell-sub tabular">{a.customer_id}</span>
                              </td>
                              <td>{historyLabel(a.history_months)}</td>
                              <td className="tabular">{a.data_from ? `${fmtDay(a.data_from, true)} – ${fmtDay(a.data_to, true)}` : "—"}</td>
                              <td>
                                <Chip tone={tone} dot>
                                  {l}
                                </Chip>
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
                <p className="xsmall muted" style={{ marginTop: 10 }}>
                  Change how much history to import under Manage &gt; Choose accounts on <Link href={integrationsHref}>Integrations</Link>. Days not imported are shown as missing, never as zero.
                </p>
              </Section>
            </>
          )}

          {current === "notifications" && (
            <Section title="Notifications" sub="Email notifications are not available yet. Today getmatics only emails team invitations.">
              <div className="pref-grid">
                <Pref icon={<IconMail />} title="Team invitations" text="Sent when someone is invited." on />
                <Pref icon={<IconAlert />} title="Sync problems" text="When Google Ads needs reconnecting." on={false} soon />
                <Pref icon={<IconTrend />} title="Weekly performance email" text="A summary every Monday." on={false} soon />
                <Pref icon={<IconSpark />} title="New insights" text="When something needs attention." on={false} soon />
              </div>
            </Section>
          )}

          {current === "billing" && (
            <Section title="Billing & Plan">
              <div className="empty" style={{ padding: "28px 12px" }}>
                <span className="icon-sq lg">
                  <IconCard size={20} />
                </span>
                <h2>Billing is not set up yet</h2>
                <p>There is no plan or invoice to manage. Usage for this workspace is on the Workspace page.</p>
                <button className="btn btn-secondary" onClick={() => setView("workspace")}>
                  See usage
                </button>
              </div>
            </Section>
          )}

          {current === "organization" && isAdmin && org && (
            <>
              <Section title="Organization">
                <OrganizationCard me={me} orgId={org.id} />
              </Section>
              <Section title="Report branding" sub="Shown on the monthly reports you send to clients. getmatics is not named on them.">
                <ReportBrandingCard orgId={org.id} />
              </Section>
            </>
          )}
        </div>
      </div>
    </>
  );
}
