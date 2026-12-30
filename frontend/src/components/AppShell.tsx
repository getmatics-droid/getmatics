"use client";

import Link from "next/link";
import { ReactNode, useEffect, useId, useState } from "react";
import { ROLE_LABEL } from "@/lib/api";
import type { Me, Workspace } from "@/lib/api";
import {
  IconBuilding,
  IconBulb,
  IconCampaigns,
  IconCheck,
  IconChat,
  IconChevronDown,
  IconClose,
  IconDashboard,
  IconDatabase,
  IconLogout,
  IconMenu,
  IconPanel,
  IconPlus,
  IconReports,
  IconSelector,
  IconSettings,
  Logo,
  LogoMark,
} from "./icons";
import { Popover } from "./Popover";
import { ADV_LEVELS, AdvLevel, GROUP_LABEL, ModuleGroup, MODULES, SettingsSection, settingsSections, Tab, visibleModules } from "@/lib/modules";
import { IconCart, IconGlobe, IconSpark } from "./icons";
import { initials } from "./ui";
import { clearChats } from "@/lib/chats";

export type { Tab } from "@/lib/modules";

const ICONS: Record<Tab, (p: { size?: number }) => ReactNode> = {
  dashboard: IconDashboard,
  chat: IconSpark,
  sales: IconCart,
  website: IconGlobe,
  insights: IconBulb,
  campaigns: IconCampaigns,
  reports: IconReports,
  data: IconDatabase,
  ai: IconChat,
  settings: IconSettings,
};

/** Every module with its icon (from the module registry). */
export const TABS = MODULES.map((m) => ({ ...m, icon: ICONS[m.id] }));

/** Modules this person's role may open: client viewers skip internal pages, AI needs the ai capability. */
export function visibleTabs(workspace?: Workspace | null) {
  return visibleModules(workspace).map((m) => ({ ...m, icon: ICONS[m.id] }));
}

export interface SubNav {
  level: AdvLevel;
  available: AdvLevel[];
  section?: SettingsSection;
}

/** A nav item with pages of its own (Advertising, Settings). Starts collapsed, and opens on those pages. */
function NavParent({ link, name, items, active, onPick }: { link: ReactNode; name: string; items: { id: string; label: string; href: string; current: boolean }[]; active: boolean; onPick?: () => void }) {
  const [open, setOpen] = useState(active);
  const id = useId();
  useEffect(() => {
    if (active) setOpen(true);
  }, [active]);
  const label = `${open ? "Hide" : "Show"} ${name} pages`;
  return (
    <>
      <div className={`nav-parent ${open ? "open" : ""}`}>
        {link}
        <button type="button" className="nav-toggle" onClick={() => setOpen((o) => !o)} aria-expanded={open} aria-controls={id} aria-label={label} title={label}>
          <IconChevronDown size={16} />
        </button>
      </div>
      {open && (
        <div className="subnav" id={id} role="group" aria-label={`${name} pages`}>
          {items.map((i) => (
            <Link key={i.id} href={i.href} aria-current={i.current ? "page" : undefined} onClick={onPick}>
              {i.label}
            </Link>
          ))}
        </div>
      )}
    </>
  );
}

function NavLinks({ me, workspace, tab, attention, onPick, collapsed, sub, badges }: { me: Me; workspace: Workspace; tab?: Tab; attention?: Partial<Record<Tab, boolean>>; onPick?: () => void; collapsed?: boolean; sub?: SubNav; badges?: Partial<Record<Tab, number>> }) {
  const tabs = visibleTabs(workspace);
  const groups = (Object.keys(GROUP_LABEL) as ModuleGroup[]).filter((g) => tabs.some((t) => t.group === g));
  const pages = (t: Tab) =>
    t === "campaigns"
      ? ADV_LEVELS.filter((l) => !l.conditional || sub?.available.includes(l.id)).map((l) => ({
          id: l.id,
          label: l.label,
          href: workspaceHref(workspace.id, t, l.id === "campaigns" ? "" : `&level=${l.id}`),
          current: tab === t && (sub?.level ?? "campaigns") === l.id,
        }))
      : t === "settings"
        ? settingsSections(me, workspace).map((x) => ({
            id: x.id,
            label: x.label,
            href: workspaceHref(workspace.id, t, x.id === "workspace" ? "" : `&section=${x.id}`),
            current: tab === t && (sub?.section ?? "workspace") === x.id,
          }))
        : null;
  return (
    <>
      {groups.map((g) => (
        <div key={g} className="nav-group" role="group" aria-label={GROUP_LABEL[g]}>
          {!collapsed && <div className="nav-label">{GROUP_LABEL[g]}</div>}
          {tabs
            .filter((t) => t.group === g)
            .map((t) => {
              const items = collapsed ? null : pages(t.id);
              const link = (
                <Link
                  key={t.id}
                  href={workspaceHref(workspace.id, t.id)}
                  aria-current={tab === t.id ? "page" : undefined}
                  onClick={onPick}
                  title={collapsed ? t.label : undefined}
                  aria-label={collapsed ? t.label : undefined}
                >
                  <t.icon />
                  <span className="nav-text">{t.label}</span>
                  {badges?.[t.id] ? (
                    <span className="nav-badge" title={`${badges[t.id]} need attention`}>
                      {badges[t.id]}
                    </span>
                  ) : attention?.[t.id] ? (
                    <span className="attn" title="Needs attention" />
                  ) : null}
                </Link>
              );
              return items ? <NavParent key={t.id} link={link} name={t.label} items={items} active={tab === t.id} onPick={onPick} /> : link;
            })}
        </div>
      ))}
    </>
  );
}

export function workspaceHref(id: string, tab?: Tab, extra = ""): string {
  return `/app/workspace/?id=${encodeURIComponent(id)}${tab ? `&tab=${tab}` : ""}${extra}`;
}

export function Brand() {
  return (
    <Link className="brand" href="/app/" aria-label="getmatics">
      <Logo />
      {/* Only shown in the collapsed sidebar, where the full logo does not fit. */}
      <span className="brand-mark">
        <LogoMark />
      </span>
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
      <a className="btn btn-ghost btn-sm icon-btn" href="/auth/logout" onClick={clearChats} title="Sign out" aria-label="Sign out">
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
  sub,
  badges,
  children,
}: {
  me: Me;
  workspace?: Workspace;
  tab?: Tab;
  attention?: Partial<Record<Tab, boolean>>;
  wide?: boolean;
  sub?: SubNav;
  badges?: Partial<Record<Tab, number>>;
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

  // Collapsed: an icon rail. Remembered per browser; narrow laptop screens start collapsed.
  const [collapsed, setCollapsed] = useState(false);
  useEffect(() => {
    const saved = localStorage.getItem("gm-sidebar");
    setCollapsed(saved ? saved === "collapsed" : window.innerWidth < 1180);
  }, []);
  const toggle = () =>
    setCollapsed((c) => {
      localStorage.setItem("gm-sidebar", c ? "open" : "collapsed");
      return !c;
    });

  const current = TABS.find((t) => t.id === tab);
  return (
    <div className={`shell ${collapsed ? "collapsed" : ""}`}>
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="sidebar" aria-label="Sidebar">
        <div className="sidebar-top">
          <Brand />
          <button className="btn btn-ghost btn-sm icon-btn collapse-btn" onClick={toggle} aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"} aria-expanded={!collapsed} title={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
            <IconPanel />
          </button>
        </div>
        {!collapsed && <Switcher me={me} workspace={workspace} />}
        {workspace && (
          <nav className="nav" aria-label="Workspace">
            <NavLinks me={me} workspace={workspace} tab={tab} attention={attention} collapsed={collapsed} sub={sub} badges={badges} />
          </nav>
        )}
        <div className="sidebar-foot">
          {workspace && tab !== "chat" && (
            <Link className="ask-card" href={workspaceHref(workspace.id, "chat")}>
              <IconSpark size={20} />
              <span className="grow" style={{ lineHeight: 1.3 }}>
                <span style={{ display: "block", fontWeight: 600 }}>Ask getmatics AI</span>
                <span className="xsmall muted">Get insights from this workspace&apos;s data</span>
              </span>
            </Link>
          )}
          {workspace && workspace.plan?.full === false && (
            <Link className="ask-card" href={workspaceHref(workspace.id, "settings", "&section=billing")}>
              <IconSpark size={20} />
              <span className="grow" style={{ lineHeight: 1.3 }}>
                <span style={{ display: "block", fontWeight: 600 }}>{workspace.plan.name === "free" ? "Free plan" : "Needs Pro"}</span>
                <span className="xsmall muted">See what Pro adds</span>
              </span>
            </Link>
          )}
          {!collapsed && <UserRow me={me} />}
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
              <nav className="nav sheet-nav" aria-label="Workspace">
                <NavLinks me={me} workspace={workspace} tab={tab} attention={attention} onPick={() => setMenu(false)} sub={sub} badges={badges} />
              </nav>
            )}
            <div style={{ padding: "0 8px" }}>
              <UserRow me={me} />
            </div>
          </div>
        </div>
      )}

      <main className="content" id="main" tabIndex={-1}>
        <div className={`content-inner ${wide ? "wide" : ""}`}>{children}</div>
      </main>
    </div>
  );
}

export function PageHead({ title, crumbs, subtitle, children }: { title: ReactNode; crumbs?: ReactNode; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        {crumbs && <div className="crumbs">{crumbs}</div>}
        <h1>{title}</h1>
        {subtitle && <div className="page-sub">{subtitle}</div>}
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
