"use client";

/*
 * Team: who can see this workspace, with which role, and invitations.
 * Owners and admins see everyone in the organization and can invite admins.
 */

import { FormEvent, ReactNode, useCallback, useEffect, useRef, useState } from "react";
import { api, Invitation, Organization, ROLE_HELP, ROLE_LABEL, Team, Workspace } from "@/lib/api";
import { fmtDay } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconBars, IconBriefcase, IconChat, IconCheckCircle, IconCopy, IconCrown, IconDownload, IconEye, IconLayers, IconLink, IconLock, IconMail, IconMore, IconPlus, IconSearch, IconSettings, IconShield, IconUsers } from "@/components/icons";
import { Popover } from "@/components/Popover";
import { LoadingState } from "@/components/states";
import { Chip, initials, Note } from "@/components/ui";

const WORKSPACE_ROLES = ["manager", "analyst", "viewer", "client_viewer"] as const;

function CopyLink({ inv }: { inv: Invitation }) {
  const [copied, setCopied] = useState(false);
  if (!inv.link) return null;
  return (
    <div className="stack" style={{ gap: 6 }}>
      <span className="small">
        {inv.emailed ? (
          <>
            <IconCheckCircle size={14} /> Invitation emailed to {inv.email}. You can also send this link yourself:
          </>
        ) : (
          <>The email could not be sent from here. Send {inv.email} this link yourself:</>
        )}
      </span>
      <div className="copy-link">
        <code>{inv.link}</code>
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={async () => {
            await navigator.clipboard?.writeText(inv.link!);
            setCopied(true);
          }}
        >
          <IconCopy /> {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <span className="xsmall muted">Only {inv.email} can use it, after signing in with that email. It expires {fmtDay(inv.expires_at, true)}.</span>
    </div>
  );
}

function InviteForm({
  roles,
  agency,
  onInvite,
  stacked = false,
}: {
  roles: readonly string[];
  agency: boolean;
  stacked?: boolean;
  onInvite: (email: string, role: string) => Promise<Invitation>;
}) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<string>(roles.includes("analyst") ? "analyst" : roles[0]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [sent, setSent] = useState<Invitation | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    setSent(null);
    try {
      setSent(await onInvite(email.trim(), role));
      setEmail("");
    } catch (err) {
      setError(handleError(err) ?? "Could not send the invitation.");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="stack" style={{ gap: 10 }}>
      <form className={`invite-form ${stacked ? "stacked" : ""}`} onSubmit={submit}>
        <div className="field">
          <label htmlFor={`inv-email-${roles.join()}`}>Email</label>
          <input id={`inv-email-${roles.join()}`} className="input" type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="name@company.com" />
        </div>
        {roles.length > 1 ? (
          <div className="field">
            <label htmlFor={`inv-role-${roles.join()}`}>Role</label>
            <select id={`inv-role-${roles.join()}`} className="input" value={role} onChange={(e) => setRole(e.target.value)}>
              {roles.map((r) => (
                <option key={r} value={r}>
                  {r === "client_viewer" && !agency ? "Client or external viewer" : ROLE_LABEL[r]}
                </option>
              ))}
            </select>
          </div>
        ) : (
          <span />
        )}
        <button className={`btn ${stacked ? "btn-secondary invite-cta" : "btn-primary"}`} disabled={busy || !email.trim()}>
          {stacked && <IconMail />}
          {busy ? "Sending…" : stacked ? "Invite team member" : "Send invitation"}
        </button>
      </form>
      {roles.length > 1 && <span className="xsmall muted">{ROLE_HELP[role]}</span>}
      {error && <span className="error-text">{error}</span>}
      {sent && <CopyLink inv={sent} />}
    </div>
  );
}

function PendingList({ items, onChange }: { items: Invitation[]; onChange: () => void }) {
  const [fresh, setFresh] = useState<Invitation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pending = items.filter((i) => i.status === "pending" || i.status === "expired");
  if (!pending.length) return null;
  return (
    <div className="stack" style={{ gap: 8 }}>
      <h3 className="small" style={{ fontWeight: 600 }}>
        Invitations
      </h3>
      <ul className="team-list">
        {pending.map((i) => (
          <li key={i.id}>
            <span className="avatar round">{initials(i.email)}</span>
            <span className="grow">
              <span className="truncate" style={{ display: "block" }}>
                {i.email}
              </span>
              <span className="xsmall muted">
                {ROLE_LABEL[i.role] ?? i.role}
                {i.workspace_name ? ` · ${i.workspace_name}` : " · all workspaces"} ·{" "}
                {i.status === "expired" ? "expired" : `expires ${fmtDay(i.expires_at)}`}
              </span>
            </span>
            <Chip tone={i.status === "expired" ? "warn" : "neutral"}>{i.status === "expired" ? "Expired" : "Pending"}</Chip>
            <button
              className="btn btn-ghost btn-sm"
              onClick={async () => {
                setError(null);
                try {
                  setFresh(await api.resendInvitation(i.id));
                  onChange();
                } catch (err) {
                  setError(handleError(err));
                }
              }}
            >
              Resend
            </button>
            <button
              className="btn btn-ghost btn-sm"
              onClick={async () => {
                setError(null);
                try {
                  await api.revokeInvitation(i.id);
                  onChange();
                } catch (err) {
                  setError(handleError(err));
                }
              }}
            >
              Revoke
            </button>
          </li>
        ))}
      </ul>
      {error && <span className="error-text">{error}</span>}
      {fresh && <CopyLink inv={fresh} />}
    </div>
  );
}

/** Mirrors backend tenancy/permissions.py CAPABILITIES: what each role can do. */
const ACCESS: { cap: string; label: string; icon: ReactNode; roles: string[] }[] = [
  { cap: "read", label: "Dashboards, insights and reports", icon: <IconBars />, roles: ["owner", "admin", "manager", "analyst", "viewer", "client_viewer"] },
  { cap: "export", label: "Download reports", icon: <IconDownload />, roles: ["owner", "admin", "manager", "analyst"] },
  { cap: "ai", label: "Connect AI apps", icon: <IconChat />, roles: ["owner", "admin", "manager", "analyst"] },
  { cap: "view_integrations", label: "See integrations", icon: <IconLink />, roles: ["owner", "admin", "manager", "analyst", "viewer"] },
  { cap: "manage", label: "Manage accounts, goals and team", icon: <IconSettings />, roles: ["owner", "admin", "manager"] },
];

const ROLE_ICON: Record<string, ReactNode> = {
  owner: <IconCrown />,
  admin: <IconShield />,
  manager: <IconBriefcase />,
  analyst: <IconBars />,
  viewer: <IconEye />,
  client_viewer: <IconUsers />,
};
const ROLE_ORDER = ["owner", "admin", "manager", "analyst", "viewer", "client_viewer"];

function AccessIcons({ role }: { role: string }) {
  return (
    <span className="access-icons">
      {ACCESS.map((a) => {
        const on = a.roles.includes(role);
        return (
          <span key={a.cap} className={on ? "on" : ""} title={`${a.label}: ${on ? "yes" : "no"}`} aria-label={`${a.label}: ${on ? "yes" : "no"}`}>
            {a.icon}
          </span>
        );
      })}
    </span>
  );
}

function Tile({ icon, label, value, color, sub }: { icon: ReactNode; label: string; value: ReactNode; color: string; sub?: ReactNode }) {
  return (
    <div className="stat-card" style={{ ["--tint" as string]: color, minHeight: 112 }}>
      <span className="stat-card-label">
        <span className="stat-card-icon">{icon}</span>
        {label}
      </span>
      <span className="stat-card-value">{value}</span>
      {sub && <span className="stat-card-foot">{sub}</span>}
    </div>
  );
}

type Row =
  | { kind: "member"; key: string; name: string; email: string; role: string; you: boolean; scope: string; editable: boolean; userId: string }
  | { kind: "invite"; key: string; name: string; email: string; role: string; inv: Invitation; scope: string };

export function TeamCard({ workspace, org }: { workspace: Workspace; org: Organization | undefined }) {
  const [team, setTeam] = useState<Team | null>(null);
  const [orgTeam, setOrgTeam] = useState<Team | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [fresh, setFresh] = useState<Invitation | null>(null);
  const invite = useRef<HTMLElement>(null);
  const isAdmin = org?.role === "owner" || org?.role === "admin";
  const agency = org?.account_type === "agency";

  const load = useCallback(() => {
    api
      .workspaceTeam(workspace.id)
      .then(setTeam)
      .catch((err) => setError(handleError(err, "Could not load the team.") ?? "Could not load the team."));
    if (isAdmin && org) api.organizationTeam(org.id).then(setOrgTeam).catch(() => undefined);
  }, [workspace.id, isAdmin, org]);
  useEffect(load, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      load();
    } catch (err) {
      setError(handleError(err));
    }
  };

  if (!team) return error ? <Note tone="bad" title="Team">{error}</Note> : <LoadingState variant="table" rows={4} label="Loading the team" />;

  const pending = team.invitations.filter((i) => i.status === "pending" || i.status === "expired");
  const rows: Row[] = [
    ...team.members.map(
      (m): Row => ({
        kind: "member",
        key: m.user_id,
        userId: m.user_id,
        name: m.name || m.email,
        email: m.email,
        role: m.role,
        you: m.is_you,
        scope: m.role === "owner" || m.role === "admin" ? "Every workspace" : workspace.name,
        editable: team.can_invite && m.org_role === "member" && !m.is_you,
      }),
    ),
    ...pending.map((i): Row => ({ kind: "invite", key: i.id, name: i.email, email: i.email, role: i.role, inv: i, scope: i.workspace_name ?? "Every workspace" })),
  ];
  const needle = q.trim().toLowerCase();
  const shown = needle ? rows.filter((r) => `${r.name} ${r.email} ${ROLE_LABEL[r.role] ?? r.role}`.toLowerCase().includes(needle)) : rows;
  const admins = team.members.filter((m) => m.role === "owner" || m.role === "admin").length;
  const counts = (role: string) => team.members.filter((m) => m.role === role).length;
  const roleLabel = (r: string) => (r === "client_viewer" && !agency ? "Client or external viewer" : ROLE_LABEL[r] ?? r);
  const goInvite = () => {
    invite.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => invite.current?.querySelector<HTMLInputElement>("input[type=email]")?.focus(), 300);
  };

  return (
    <div className="stack">
      <div className="stat-grid">
        <Tile icon={<IconUsers />} label="Team members" value={team.members.length} color="var(--c-growth)" sub={`with access to ${workspace.name}`} />
        <Tile icon={<IconLayers />} label="Roles" value={ROLE_ORDER.length} color="var(--c-conv)" sub="Owner to client viewer" />
        <Tile icon={<IconLock />} label="Admins" value={admins} color="var(--c-traffic)" sub="Owners and admins" />
        <Tile icon={<IconMail />} label="Pending invites" value={pending.length} color="var(--c-decline)" sub={pending.some((i) => i.status === "expired") ? "Some have expired" : "Awaiting sign-in"} />
      </div>

      {error && <Note tone="bad" title="That didn't work">{error}</Note>}

      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-head" style={{ flexWrap: "wrap", gap: 10 }}>
          <h2>Team members ({team.members.length})</h2>
          <div className="row wrap" style={{ gap: 8 }}>
            <label className="search-input">
              <IconSearch />
              <span className="sr-only">Search team members</span>
              <input className="input" style={{ height: 36, width: 240 }} placeholder="Search team members…" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            {team.can_invite && (
              <button className="btn btn-primary btn-sm" style={{ height: 36 }} onClick={goInvite}>
                <IconPlus /> Invite member
              </button>
            )}
          </div>
        </div>
        <div className="table-wrap">
          <table className="data team-table">
            <thead>
              <tr>
                <th>Member</th>
                <th>Role</th>
                <th title="Dashboards · Downloads · AI · Integrations · Manage">Access</th>
                <th>Status</th>
                <th>Can see</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.key}>
                  <td>
                    <span className="row" style={{ gap: 10 }}>
                      <span className="avatar round">{initials(r.name)}</span>
                      <span style={{ minWidth: 0 }}>
                        <span className="row" style={{ gap: 6, fontWeight: 500 }}>
                          <span className="truncate">{r.name}</span>
                          {r.kind === "member" && r.you && <span className="you-chip">You</span>}
                        </span>
                        {r.name !== r.email && <span className="cell-sub truncate">{r.email}</span>}
                      </span>
                    </span>
                  </td>
                  <td>
                    {r.kind === "member" && r.editable ? (
                      <select className="select" style={{ width: 150 }} value={r.role} aria-label={`Role of ${r.email}`} onChange={(e) => act(() => api.setWorkspaceRole(workspace.id, r.userId, e.target.value))}>
                        {WORKSPACE_ROLES.map((x) => (
                          <option key={x} value={x}>
                            {ROLE_LABEL[x]}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <span className="role-chip" title={ROLE_HELP[r.role]}>
                        {ROLE_ICON[r.role]} {ROLE_LABEL[r.role] ?? r.role}
                      </span>
                    )}
                  </td>
                  <td>
                    <AccessIcons role={r.role} />
                  </td>
                  <td>
                    {r.kind === "member" ? (
                      <Chip tone="good">Active</Chip>
                    ) : r.inv.status === "expired" ? (
                      <Chip tone="warn">Expired</Chip>
                    ) : (
                      <span title={`Invited ${fmtDay(r.inv.created_at, true)} · expires ${fmtDay(r.inv.expires_at, true)}`}>
                        <Chip tone="busy">Pending</Chip>
                      </span>
                    )}
                  </td>
                  <td className="small ink-2">
                    {r.scope}
                    {r.kind === "invite" && <span className="cell-sub">Invited {fmtDay(r.inv.created_at, true)}</span>}
                  </td>
                  <td className="num">
                    {(r.kind === "member" ? r.editable : team.can_invite) && (
                      <Popover
                        trigger={(open, toggle) => (
                          <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label={`Actions for ${r.email}`}>
                            <IconMore />
                          </button>
                        )}
                      >
                        {(close) =>
                          r.kind === "member" ? (
                            <div style={{ minWidth: 200 }}>
                              <button className="menu-item" onClick={() => { close(); void act(() => api.removeFromWorkspace(workspace.id, r.userId)); }}>
                                Remove from {workspace.name}
                              </button>
                            </div>
                          ) : (
                            <div style={{ minWidth: 180 }}>
                              <button className="menu-item" onClick={() => { close(); void act(async () => setFresh(await api.resendInvitation(r.inv.id))); }}>
                                <IconMail /> Resend invitation
                              </button>
                              <button className="menu-item" onClick={() => { close(); void act(() => api.revokeInvitation(r.inv.id)); }}>
                                Revoke invitation
                              </button>
                            </div>
                          )
                        }
                      </Popover>
                    )}
                  </td>
                </tr>
              ))}
              {shown.length === 0 && (
                <tr>
                  <td colSpan={6} className="muted small" style={{ textAlign: "center", padding: 24 }}>
                    No one matches “{q}”.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        {fresh && (
          <div style={{ padding: "0 22px 16px" }}>
            <CopyLink inv={fresh} />
          </div>
        )}
      </section>

      <div className="grid-12">
        <div className={team.can_invite ? "span-7" : "span-12"}>
          <section className="card" style={{ height: "100%" }}>
            <div className="card-head">
              <div>
                <h2>Roles and permissions</h2>
                <span className="xsmall muted">What each role can do in this workspace</span>
              </div>
            </div>
            <div className="card-body">
              <ul className="role-list">
                {ROLE_ORDER.map((r) => (
                  <li key={r}>
                    <span className="role-icon">{ROLE_ICON[r]}</span>
                    <strong>{roleLabel(r)}</strong>
                    <span className="small muted grow">{ROLE_HELP[r]}</span>
                    <span className="count-chip">
                      {counts(r)} member{counts(r) === 1 ? "" : "s"}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          </section>
        </div>
        {team.can_invite && (
          <div className="span-5">
            <section className="card" ref={invite} style={{ height: "100%" }}>
              <div className="card-head">
                <div>
                  <h2>Invite your team</h2>
                  <span className="xsmall muted">Add people to {workspace.name}</span>
                </div>
              </div>
              <div className="card-body stack" style={{ gap: 16 }}>
                <ol className="invite-steps" aria-label="How invitations work">
                  <li>
                    <span style={{ ["--tint" as string]: "var(--c-growth)" }}>
                      <IconMail size={20} />
                    </span>
                    Send invite
                  </li>
                  <li>
                    <span style={{ ["--tint" as string]: "var(--c-conv)" }}>
                      <IconUsers size={20} />
                    </span>
                    Assign role
                  </li>
                  <li>
                    <span style={{ ["--tint" as string]: "var(--c-traffic)" }}>
                      <IconCheckCircle size={20} />
                    </span>
                    Collaborate
                  </li>
                </ol>
                <InviteForm roles={WORKSPACE_ROLES} agency={agency} onInvite={(email, role) => api.invite(workspace.id, email, role).finally(load)} stacked />
              </div>
            </section>
          </div>
        )}
      </div>

      {isAdmin && org && orgTeam && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2>Organization admins</h2>
              <span className="xsmall muted">Admins see and manage every {agency ? "client" : "workspace"} in {org.name}, and the team.</span>
            </div>
          </div>
          <div className="card-body stack" style={{ gap: 12 }}>
            <ul className="team-list">
              {orgTeam.members
                .filter((m) => m.role === "owner" || m.role === "admin")
                .map((m) => (
                  <li key={m.user_id}>
                    <span className="avatar round">{initials(m.name || m.email)}</span>
                    <span className="grow truncate">
                      {m.name || m.email}
                      {m.is_you ? <span className="muted"> (you)</span> : null}
                    </span>
                    <span className="role-chip">
                      {ROLE_ICON[m.role]} {ROLE_LABEL[m.role]}
                    </span>
                    {m.role === "admin" && !m.is_you && (
                      <button className="btn btn-ghost btn-sm" onClick={() => act(() => api.setOrgRole(org.id, m.user_id, "member"))}>
                        Remove admin
                      </button>
                    )}
                  </li>
                ))}
            </ul>
            <InviteForm roles={["admin"]} agency={agency} onInvite={(email) => api.inviteAdmin(org.id, email).finally(load)} />
            <PendingList items={orgTeam.invitations.filter((i) => i.role === "admin")} onChange={load} />
          </div>
        </section>
      )}
    </div>
  );
}
