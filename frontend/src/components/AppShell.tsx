"use client";

import Link from "next/link";
import { ReactNode, useEffect, useState } from "react";
import { ROLE_LABEL } from "@/lib/api";
import type { Me, Workspace } from "@/lib/api";
import {
  IconBuilding,
  IconBulb,
  IconCampaigns,
  IconCheck,
  IconChat,
  IconClose,
  IconDashboard,
  IconDatabase,
  IconLogout,
  IconMenu,
  IconPlus,
  IconReports,
  IconSelector,
  IconSettings,
  LogoMark,
} from "./icons";
import { Popover } from "./Popover";
import { initials } from "./ui";

export type Tab = "dashboard" | "insights" | "campaigns" | "reports" | "data" | "ai" | "settings";

export const TABS: { id: Tab; label: string; icon: (p: { size?: number }) => ReactNode }[] = [
  // Module names from the Developer Guidelines; the URL ids stay the same so old links keep working.
  { id: "dashboard", label: "Overview", icon: IconDashboard },
  { id: "insights", label: "Insights", icon: IconBulb },
  { id: "campaigns", label: "Advertising", icon: IconCampaigns },
  { id: "reports", label: "Reports", icon: IconReports },
  { id: "data", label: "Integrations", icon: IconDatabase },
  { id: "ai", label: "AI connections", icon: IconChat },
  { id: "settings", label: "Settings", icon: IconSettings },
];

/** Tabs this person's role may open: client viewers skip internal pages, AI needs the ai capability. */
export function visibleTabs(workspace?: Workspace | null) {
  const caps = workspace?.capabilities ?? [];
  return TABS.filter((t) => {
    if (t.id === "data") return caps.includes("view_integrations");
    if (t.id === "ai") return caps.includes("ai");
    return true;
  });
}

export function workspaceHref(id: string, tab?: Tab, extra = ""): string {
  return `/app/workspace/?id=${encodeURIComponent(id)}${tab ? `&tab=${tab}` : ""}${extra}`;
}

export function Brand() {
  return (
    <Link className="brand" href="/app/">
      <span className="brand-mark">
        <LogoMark />
      </span>
      getmatics
    </Link>
  );
}

function Switcher({ me, workspace }: { me: Me; workspace?: Workspace }) {
  const org = me.organizations.find((o) => o.id === workspace?.organization_id);
  return (
    <Popover
      align="left"
      className="switcher-anchor"
      trigger={(open, toggle) => (
        <button className="switcher" aria-expanded={open} onClick={toggle}>
          <span className="avatar">{initials(workspace?.name ?? org?.name ?? "")}</span>
          <span className="grow" style={{ lineHeight: 1.25 }}>
            <span className="truncate" style={{ display: "block", fontWeight: 500 }}>
              {workspace?.name ?? "Choose a workspace"}
            </span>
            <span className="xsmall muted truncate" style={{ display: "block" }}>
              {org
                ? org.account_type === "agency"
                  ? `Client of ${org.name}`
                  : org.name !== workspace?.name
                    ? org.name
                    : `Business · ${ROLE_LABEL[workspace?.role ?? org.role] ?? org.role}`
                : `${me.organizations.length} organization${me.organizations.length === 1 ? "" : "s"}`}
            </span>
          </span>
          <IconSelector />
        </button>
      )}
    >
      {(close) => (
        <div style={{ width: 260, maxHeight: 420, overflowY: "auto" }}>
          {me.organizations.map((o) => (
            <div key={o.id}>
              <div className="menu-head">
                {o.name}
                {o.account_type === "agency" ? " · clients" : ""}
              </div>
              {o.workspaces.map((w) => (
                <Link key={w.id} className="menu-item" href={workspaceHref(w.id)} onClick={close}>
                  <span className="avatar" style={{ width: 22, height: 22, fontSize: 10, borderRadius: 6 }}>
                    {initials(w.name)}
                  </span>
                  <span className="truncate grow">{w.name}</span>
                  {w.id === workspace?.id && <IconCheck className="check" />}
                </Link>
              ))}
            </div>
          ))}
          <div className="menu-sep" />
          <Link className="menu-item" href="/app/?all=1" onClick={close}>
            <IconBuilding /> All workspaces
          </Link>
          <Link className="menu-item" href="/app/onboarding/" onClick={close}>
            <IconPlus /> New organization
          </Link>
        </div>
      )}
    </Popover>
  );
}

function UserRow({ me }: { me: Me }) {
  const name = [me.first_name, me.last_name].filter(Boolean).join(" ");
  return (
    <div className="user-row">
      <span className="avatar round">{initials(name || me.email)}</span>
      <span className="grow">
        <span className="truncate" style={{ display: "block", fontWeight: 500 }}>
          {name || me.email.split("@")[0]}
        </span>
        <span className="xsmall muted truncate" style={{ display: "block" }}>
          {me.email}
        </span>
      </span>
      <a className="btn btn-ghost btn-sm icon-btn" href="/auth/logout" title="Sign out" aria-label="Sign out">
        <IconLogout />
      </a>
    </div>
  );
}

export function AppShell({
  me,
  workspace,
  tab,
  attention,
  wide = false,
  children,
}: {
  me: Me;
  workspace?: Workspace;
  tab?: Tab;
  attention?: Partial<Record<Tab, boolean>>;
  wide?: boolean;
  children: ReactNode;
}) {
  const [menu, setMenu] = useState(false);
  useEffect(() => setMenu(false), [tab, workspace?.id]);
  useEffect(() => {
    if (!menu) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenu(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [menu]);

  const current = TABS.find((t) => t.id === tab);
  return (
    <div className="shell">
      <aside className="sidebar">
        <Brand />
        <Switcher me={me} workspace={workspace} />
        {workspace && (
          <nav className="nav" aria-label="Workspace">
            {visibleTabs(workspace).map((t) => (
              <Link key={t.id} href={workspaceHref(workspace.id, t.id)} aria-current={tab === t.id ? "page" : undefined}>
                <t.icon />
                {t.label}
                {attention?.[t.id] ? <span className="attn" title="Needs attention" /> : null}
              </Link>
            ))}
          </nav>
        )}
        <div className="sidebar-foot">
          <UserRow me={me} />
        </div>
      </aside>

      <header className="mobilebar">
        <Brand />
        <div className="row">
          {current && <span className="small ink-2">{current.label}</span>}
          <button className="btn btn-secondary btn-sm" onClick={() => setMenu(true)} aria-expanded={menu}>
            <IconMenu /> Menu
          </button>
        </div>
      </header>
      {menu && (
        <div className="sheet-backdrop" onClick={() => setMenu(false)}>
          <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Menu">
            <div className="spread" style={{ padding: "14px 16px 4px" }}>
              <div style={{ flex: 1, minWidth: 0 }}>
                <Switcher me={me} workspace={workspace} />
              </div>
              <button className="btn btn-ghost btn-sm icon-btn" onClick={() => setMenu(false)} aria-label="Close menu">
                <IconClose />
              </button>
            </div>
            {workspace && (
              <nav className="menu-grid" aria-label="Workspace">
                {visibleTabs(workspace).map((t) => (
                  <Link key={t.id} href={workspaceHref(workspace.id, t.id)} aria-current={tab === t.id ? "page" : undefined} onClick={() => setMenu(false)}>
                    <t.icon size={20} />
                    {t.label}
                  </Link>
                ))}
              </nav>
            )}
            <div style={{ padding: "0 8px" }}>
              <UserRow me={me} />
            </div>
          </div>
        </div>
      )}

      <main className="content">
        <div className={`content-inner ${wide ? "wide" : ""}`}>{children}</div>
      </main>
    </div>
  );
}

export function PageHead({ title, crumbs, children }: { title: ReactNode; crumbs?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        {crumbs && <div className="crumbs">{crumbs}</div>}
        <h1>{title}</h1>
      </div>
      {children && <div className="toolbar">{children}</div>}
    </header>
  );
}

export function FullPageLoading() {
  return (
    <div style={{ minHeight: "100vh", display: "grid", placeItems: "center" }}>
      <div className="row muted small">
        <span className="brand-mark" style={{ width: 22, height: 22 }}>
          <LogoMark size={12} />
        </span>
        Loading…
      </div>
    </div>
  );
}
