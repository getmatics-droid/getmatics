/*
 * Module registry: every section of a workspace, what it needs, and whether it works yet.
 *
 * The navigation, the integration catalog and the "needs connection" states all read
 * from here, so a module is described once. Rule from the Developer Guidelines: hide
 * or label unavailable modules; never imply that a future integration works. Planned
 * modules therefore never appear in the navigation; they are listed, labelled
 * "Planned", in the integration catalog only.
 */

import type { Capability, Me, Workspace } from "./api";

export type Tab = "dashboard" | "chat" | "sales" | "website" | "insights" | "campaigns" | "reports" | "data" | "ai" | "settings";
export type ModuleGroup = "analyse" | "connect" | "manage";
export type SourceId = "google_ads" | "meta_ads" | "tiktok_ads" | "shopify" | "woocommerce" | "ga4" | "search_console" | "crm" | "finance";

export const GROUP_LABEL: Record<ModuleGroup, string> = {
  analyse: "Analyse",
  connect: "Connect",
  manage: "Manage",
};

export interface ModuleDef {
  id: Tab;
  label: string;
  group: ModuleGroup;
  /** Capability needed to see the module at all. */
  requires?: Capability;
  /** Data source the module shows; without it the page explains what to connect. */
  source?: SourceId;
  description: string;
}

// URL ids (dashboard, campaigns, data) stay as they were so old links keep working.
export const MODULES: ModuleDef[] = [
  { id: "dashboard", label: "Overview", group: "analyse", source: "google_ads", description: "Key figures, trend, goals and what needs attention." },
  { id: "chat", label: "getmatics AI", group: "analyse", description: "Ask questions about this workspace and get insights from its data." },
  { id: "sales", label: "Sales", group: "analyse", source: "shopify", description: "Store sales, products, customers and profit from Shopify." },
  { id: "website", label: "Website", group: "analyse", requires: "website", source: "ga4", description: "Website traffic from Google Analytics and organic search from Search Console." },
  { id: "insights", label: "Insights", group: "analyse", source: "google_ads", description: "What is working, what to fix and answers to common questions." },
  { id: "campaigns", label: "Advertising", group: "analyse", source: "google_ads", description: "Campaigns, ad groups, ads, keywords and search terms." },
  { id: "reports", label: "Reports", group: "analyse", source: "google_ads", description: "Download any report as CSV." },
  { id: "data", label: "Integrations", group: "connect", requires: "view_integrations", description: "Connected platforms and import status." },
  { id: "ai", label: "AI connections", group: "connect", requires: "ai", description: "Let ChatGPT or Claude read this workspace." },
  { id: "settings", label: "Settings", group: "manage", description: "Goals, profile and team." },
];

export function visibleModules(workspace?: Workspace | null): ModuleDef[] {
  const caps = workspace?.capabilities ?? [];
  return MODULES.filter((m) => !m.requires || caps.includes(m.requires));
}

export function moduleById(id: Tab | undefined): ModuleDef | undefined {
  return MODULES.find((m) => m.id === id);
}

/** Data sources, available or planned. Planned ones carry no action anywhere. */
export type SourceCategory = "ads" | "commerce" | "analytics" | "crm";

export const CATEGORY_LABEL: Record<SourceCategory, string> = {
  ads: "Advertising",
  commerce: "Commerce",
  analytics: "Analytics and SEO",
  crm: "CRM and finance",
};

export interface SourceDef {
  id: SourceId;
  name: string;
  category: SourceCategory;
  status: "available" | "planned";
  provides: string;
}

export const SOURCES: SourceDef[] = [
  { id: "google_ads", name: "Google Ads", category: "ads", status: "available", provides: "Spend, clicks, conversions and Google-reported conversion value." },
  { id: "meta_ads", name: "Meta Ads", category: "ads", status: "available", provides: "Facebook and Instagram ad spend, link clicks and Meta-reported conversions." },
  { id: "tiktok_ads", name: "TikTok Ads", category: "ads", status: "planned", provides: "TikTok ad spend and results." },
  { id: "shopify", name: "Shopify", category: "commerce", status: "available", provides: "Verified sales, orders, refunds and customers. Needed for revenue and profit." },
  { id: "woocommerce", name: "WooCommerce", category: "commerce", status: "planned", provides: "Orders and refunds from WooCommerce stores." },
  { id: "ga4", name: "Google Analytics 4", category: "analytics", status: "available", provides: "Website sessions, channels, landing pages and key events." },
  { id: "search_console", name: "Search Console", category: "analytics", status: "available", provides: "Organic Google Search clicks, impressions, queries and positions." },
  { id: "crm", name: "CRM or manual outcomes", category: "crm", status: "planned", provides: "Qualified leads, meetings and closed deals." },
  { id: "finance", name: "Accounting", category: "crm", status: "planned", provides: "Costs and margins for profit reporting." },
];

/** The sources as this person sees them: Google Analytics and Search Console stay
 * "planned" where they are switched off on the server (before Google verifies them),
 * and Meta Ads where the server has no Meta app set up. */
export function sourcesFor(webEnabled: boolean, metaEnabled = false): SourceDef[] {
  const off = (id: SourceId) => ((id === "ga4" || id === "search_console") && !webEnabled) || (id === "meta_ads" && !metaEnabled);
  return SOURCES.map((s) => (off(s.id) ? { ...s, status: "planned" as const } : s));
}

/**
 * Advertising sub-pages (URL ?tab=campaigns&level=...). Products and asset groups only
 * show when the workspace has Shopping or Performance Max data for them.
 */
export type AdvLevel = "campaigns" | "ad_groups" | "keywords" | "search_terms" | "ads" | "products" | "asset_groups";

export const ADV_LEVELS: { id: AdvLevel; label: string; conditional?: boolean; description: string }[] = [
  { id: "campaigns", label: "Campaigns", description: "Campaign performance and marketing efficiency." },
  { id: "ad_groups", label: "Ad groups", description: "Ad group performance and where to focus." },
  { id: "keywords", label: "Keywords", description: "Keyword performance and spend without conversions." },
  { id: "search_terms", label: "Search terms", description: "What people actually searched before clicking your ads." },
  { id: "ads", label: "Ads", description: "Performance of each ad." },
  { id: "products", label: "Products", conditional: true, description: "Product performance from Shopping and Performance Max." },
  { id: "asset_groups", label: "Asset groups", conditional: true, description: "Performance Max asset groups." },
];

/** Settings pages: the sidebar's sub menu under Settings (URL: ?tab=settings&section=). */
export type SettingsSection = "workspace" | "goals" | "costs" | "team" | "connections" | "data" | "notifications" | "billing" | "organization";

const SETTINGS: { id: SettingsSection; label: string; sub: string; requires?: Capability; admin?: boolean }[] = [
  { id: "workspace", label: "Workspace", sub: "General workspace settings" },
  { id: "goals", label: "Business goals", sub: "Targets and what counts as a result" },
  { id: "costs", label: "Your costs", sub: "What profit takes off your sales" },
  { id: "team", label: "Team & Access", sub: "Team members and roles", requires: "view_team" },
  { id: "connections", label: "Connections", sub: "Your integrated accounts", requires: "view_integrations" },
  { id: "data", label: "Data & Sync", sub: "Refresh schedule and history", requires: "view_integrations" },
  { id: "notifications", label: "Notifications", sub: "Alerts, reports and updates" },
  { id: "billing", label: "Billing & Plan", sub: "Subscription and usage" },
  { id: "organization", label: "Organization", sub: "Name, account type and report branding", admin: true },
];

/** The settings pages this person may open. The first one is always there. */
export function settingsSections(me: Me, workspace: Workspace) {
  const role = me.organizations.find((o) => o.id === workspace.organization_id)?.role;
  const isAdmin = role === "owner" || role === "admin";
  return SETTINGS.filter((x) => (!x.requires || workspace.capabilities.includes(x.requires)) && (!x.admin || isAdmin));
}

/** The settings page an address asks for, if this person may open it. */
export function settingsSection(me: Me, workspace: Workspace, asked: string | null): SettingsSection {
  return settingsSections(me, workspace).find((x) => x.id === asked)?.id ?? "workspace"; // also old ?section=profile
}
