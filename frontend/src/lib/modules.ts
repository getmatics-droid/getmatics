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
export type SourceId = "google_ads" | "shopify" | "meta_ads" | "ga4" | "crm";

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
export interface SourceDef {
  id: SourceId;
  name: string;
  status: "available" | "planned";
  provides: string;
}

export const SOURCES: SourceDef[] = [
  { id: "google_ads", name: "Google Ads", status: "available", provides: "Spend, clicks, conversions and Google-reported conversion value." },
  { id: "shopify", name: "Shopify", status: "planned", provides: "Verified sales, orders, refunds and customers. Needed for revenue and profit." },
  { id: "meta_ads", name: "Meta Ads", status: "planned", provides: "Facebook and Instagram ad spend and results." },
  { id: "ga4", name: "Google Analytics 4", status: "planned", provides: "Website traffic and on-site behaviour." },
  { id: "crm", name: "CRM or manual outcomes", status: "planned", provides: "Qualified leads, meetings and closed deals." },
];
