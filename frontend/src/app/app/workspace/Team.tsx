"use client";

/*
 * Team: who can see this workspace, with which role, and invitations.
 * Owners and admins see everyone in the organization and can invite admins.
 */

import { FormEvent, useCallback, useEffect, useState } from "react";
import { api, Invitation, Organization, ROLE_HELP, ROLE_LABEL, Team, Workspace } from "@/lib/api";
import { fmtDay } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconCheckCircle, IconCopy } from "@/components/icons";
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
}: {
  roles: readonly string[];
  agency: boolean;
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
      <form className="invite-form" onSubmit={submit}>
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
        <button className="btn btn-primary" disabled={busy || !email.trim()}>
          {busy ? "Sending…" : "Send invitation"}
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

export function TeamCard({ workspace, org }: { workspace: Workspace; org: Organization | undefined }) {
  const [team, setTeam] = useState<Team | null>(null);
  const [orgTeam, setOrgTeam] = useState<Team | null>(null);
  const [error, setError] = useState<string | null>(null);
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

  if (error) return <Note tone="bad" title="Team">{error}</Note>;
  if (!team) return null;
  const changeRole = async (userId: string, role: string) => {
    try {
      await api.setWorkspaceRole(workspace.id, userId, role);
      load();
    } catch (err) {
      setError(handleError(err));
    }
  };
  const remove = async (userId: string) => {
    try {
      await api.removeFromWorkspace(workspace.id, userId);
      load();
    } catch (err) {
      setError(handleError(err));
    }
  };

  return (
    <div className="stack" style={{ gap: 18 }}>
      <ul className="team-list">
        {team.members.map((m) => {
          const editable = team.can_invite && m.org_role === "member" && !m.is_you;
          return (
            <li key={m.user_id}>
              <span className="avatar round">{initials(m.name || m.email)}</span>
              <span className="grow">
                <span className="truncate" style={{ display: "block", fontWeight: 500 }}>
                  {m.name || m.email}
                  {m.is_you ? <span className="muted"> (you)</span> : null}
                </span>
                <span className="xsmall muted truncate" style={{ display: "block" }}>
                  {m.name ? m.email : ""}
                  {m.role === "owner" || m.role === "admin" ? `${m.name ? " · " : ""}every workspace` : ""}
                </span>
              </span>
              {editable ? (
                <>
                  <select className="input" style={{ width: 160, height: 32 }} value={m.role} aria-label={`Role of ${m.email}`} onChange={(e) => changeRole(m.user_id, e.target.value)}>
                    {WORKSPACE_ROLES.map((r) => (
                      <option key={r} value={r}>
                        {ROLE_LABEL[r]}
                      </option>
                    ))}
                  </select>
                  <button className="btn btn-ghost btn-sm" onClick={() => remove(m.user_id)}>
                    Remove
                  </button>
                </>
              ) : (
                <Chip tone={m.role === "owner" || m.role === "admin" ? "good" : "neutral"} title={ROLE_HELP[m.role]}>
                  {ROLE_LABEL[m.role] ?? m.role}
                </Chip>
              )}
            </li>
          );
        })}
      </ul>

      {team.can_invite && (
        <div className="stack" style={{ gap: 8 }}>
          <h3 className="small" style={{ fontWeight: 600 }}>
            Invite to {workspace.name}
          </h3>
          <InviteForm roles={WORKSPACE_ROLES} agency={agency} onInvite={(email, role) => api.invite(workspace.id, email, role).finally(load)} />
        </div>
      )}
      <PendingList items={team.invitations} onChange={load} />

      {isAdmin && org && orgTeam && (
        <div className="stack" style={{ gap: 8, paddingTop: 14, borderTop: "1px solid var(--line)" }}>
          <h3 className="small" style={{ fontWeight: 600 }}>
            Organization admins
          </h3>
          <p className="xsmall muted">Admins see and manage every {agency ? "client" : "workspace"} in {org.name}, and the team.</p>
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
                  <Chip tone="good">{ROLE_LABEL[m.role]}</Chip>
                  {m.role === "admin" && !m.is_you && (
                    <button
                      className="btn btn-ghost btn-sm"
                      onClick={async () => {
                        try {
                          await api.setOrgRole(org.id, m.user_id, "member");
                          load();
                        } catch (err) {
                          setError(handleError(err));
                        }
                      }}
                    >
                      Remove admin
                    </button>
                  )}
                </li>
              ))}
          </ul>
          <InviteForm roles={["admin"]} agency={agency} onInvite={(email) => api.inviteAdmin(org.id, email).finally(load)} />
          <PendingList items={orgTeam.invitations.filter((i) => i.role === "admin")} onChange={load} />
        </div>
      )}
    </div>
  );
}
