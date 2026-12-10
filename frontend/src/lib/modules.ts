/*
 * Module registry: every section of a workspace, what it needs, and whether it works yet.
 *
 * The navigation, the integration catalog and the "needs connection" states all read
 * from here, so a module is described once. Rule from the Developer Guidelines: hide
 * or label unavailable modules; never imply that a future integration works. Planned
 * modules therefore never appear in the navigation; they are listed, labelled
 * "Planned", in the integration catalog only.
 */

import type { Capability, Workspace } from "./api";

export type Tab = "dashboard" | "insights" | "campaigns" | "reports" | "data" | "ai" | "settings";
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
  { id: "meta_ads", name: "Meta Ads", category: "ads", status: "planned", provides: "Facebook and Instagram ad spend and results." },
  { id: "tiktok_ads", name: "TikTok Ads", category: "ads", status: "planned", provides: "TikTok ad spend and results." },
  { id: "shopify", name: "Shopify", category: "commerce", status: "planned", provides: "Verified sales, orders, refunds and customers. Needed for revenue and profit." },
  { id: "woocommerce", name: "WooCommerce", category: "commerce", status: "planned", provides: "Orders and refunds from WooCommerce stores." },
  { id: "ga4", name: "Google Analytics 4", category: "analytics", status: "planned", provides: "Website traffic and on-site behaviour." },
  { id: "search_console", name: "Search Console", category: "analytics", status: "planned", provides: "Organic search clicks, impressions and queries." },
  { id: "crm", name: "CRM or manual outcomes", category: "crm", status: "planned", provides: "Qualified leads, meetings and closed deals." },
  { id: "finance", name: "Accounting", category: "crm", status: "planned", provides: "Costs and margins for profit reporting." },
];
