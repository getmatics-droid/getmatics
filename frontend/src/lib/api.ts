/** Organization role. Owners and admins see and manage every workspace. */
export type Role = "owner" | "admin" | "member";
/** Effective role in one workspace. */
export type WorkspaceRole = "owner" | "admin" | "manager" | "analyst" | "viewer" | "client_viewer";
export type Capability = "read" | "export" | "ai" | "view_integrations" | "view_team" | "manage" | "invite"
  /** Added in the portal when Google Analytics / Search Console are switched on for this person. */
  | "website";
export type AccountType = "business" | "agency";
export type BusinessModel = "ecommerce" | "lead_generation" | "local" | "saas" | "other";

export const ROLE_LABEL: Record<string, string> = {
  owner: "Owner",
  admin: "Admin",
  member: "Member",
  manager: "Manager",
  analyst: "Analyst",
  viewer: "Viewer",
  client_viewer: "Client viewer",
};

export const ROLE_HELP: Record<string, string> = {
  owner: "Full access to every workspace, the team and the organization.",
  admin: "Full access to every workspace and the team.",
  manager: "Manages this workspace: accounts, goals, profile and invitations.",
  analyst: "Reads everything, downloads reports and connects AI.",
  viewer: "Reads dashboards, insights and reports.",
  client_viewer: "For your client: reads dashboards and reports; no internal pages.",
};

export const BUSINESS_MODELS: Record<BusinessModel, string> = {
  ecommerce: "E-commerce",
  lead_generation: "Services and lead generation",
  local: "Local business",
  saas: "SaaS or subscriptions",
  other: "Other",
};

export interface Profile {
  website: string | null;
  industry: string | null;
  business_model: BusinessModel | null;
  country: string | null;
  currency: string | null;
  time_zone: string | null;
}

export type GoogleAdsStatus =
  | "not_connected"
  | "connected"
  | "needs_reconnect"
  | "error"
  | "disconnected";

/** What a workspace may use (backend billing/plans.py). */
export interface Plan {
  name: "off" | "included" | "pro" | "free" | "locked";
  full: boolean;
}

export type BillingInterval = "month" | "year";

/** One question in the app costs one credit. */
export interface Credits {
  weekly: number;
  weekly_left: number;
  earned: number;
  resets_on: string;
}

export interface Billing {
  plan: Plan;
  credits: Credits | null;
  /** Only for the person who created the account. */
  referral: { link: string; credits_each: number; joined: number; paid: number } | null;
  can_manage: boolean;
  can_pay: boolean;
  /** Where this workspace pays. Shopify: it connected a store before paying. */
  provider: "stripe" | "shopify";
  /** The store whose Shopify bill the plan goes on. */
  store: string | null;
  test_mode: boolean;
  currency: string;
  prices: Record<BillingInterval, number>;
  subscription: { status: string; interval: BillingInterval | null; period_end: string | null; ends_at: string | null } | null;
}

export interface Workspace extends Profile {
  id: string;
  organization_id: string;
  name: string;
  google_ads_status: GoogleAdsStatus;
  role: WorkspaceRole | null;
  capabilities: Capability[];
  archived_at?: string | null;
  plan?: Plan;
}

export interface TeamMember {
  user_id: string;
  email: string;
  name: string | null;
  role: string;
  org_role: string;
  workspaces: { id: string; name: string; role: string }[];
  is_you: boolean;
}

export interface Invitation {
  id: string;
  email: string;
  role: string;
  workspace_id: string | null;
  workspace_name: string | null;
  status: "pending" | "expired" | "accepted" | "revoked";
  created_at: string;
  expires_at: string;
  emailed: boolean;
  link: string | null;
}

export interface Team {
  members: TeamMember[];
  invitations: Invitation[];
  can_invite: boolean;
  can_manage_admins: boolean;
}

export interface PendingInvitation {
  id: string;
  organization_name: string;
  workspace_name: string | null;
  role: string;
  invited_by: string | null;
  expires_at: string;
}

export interface AdAccount {
  customer_id: string;
  name: string | null;
  currency_code: string | null;
  time_zone: string | null;
  is_manager: boolean;
  is_test_account: boolean;
  google_status: string | null;
  manager_customer_id: string | null;
  level: number;
  accessible: boolean;
  selectable: boolean;
  selected: boolean;
  history_months: number;
  /** The workspace that has this account otherwise (moving it brings its history). */
  other_workspace_id: string | null;
  other_workspace_name: string | null;
  /** True: it is being imported there now; false: it was there before. */
  other_selected: boolean;
  /** Also imported in these workspaces (set up before one account = one workspace). */
  also_in: string[];
  google_email: string | null;
  /** Meta: the business portfolio the account was found through. */
  business_name?: string | null;
  /** Meta: events counted as conversions (null: the default, purchases and leads). */
  conversion_events?: string[] | null;
}

export type AdPlatform = "google_ads" | "meta_ads";

export const PLATFORM_LABEL: Record<AdPlatform, string> = { google_ads: "Google Ads", meta_ads: "Meta Ads" };

/** Meta: an event that can count as a conversion. */
export interface ConversionEventOption {
  key: string;
  label: string;
  default: boolean;
}

/** A connected login: Google logins are shared by the organization's workspaces, Facebook logins belong to one workspace. */
export interface GoogleLogin {
  id: string;
  google_email: string | null;
  status: Exclude<GoogleAdsStatus, "not_connected">;
  connected_at: string | null;
  accounts_refreshed_at: string | null;
  last_error: string | null;
  can_manage: boolean;
  /** Meta user logins stop working after about 60 days (null: no end date). */
  expires_at?: string | null;
}

export interface GoogleAdsConnection {
  platform?: AdPlatform;
  workspace_id: string;
  organization_id: string;
  logins: GoogleLogin[];
  configured: boolean;
  missing_settings: string[];
  can_manage: boolean;
  status: GoogleAdsStatus;
  google_email: string | null;
  connected_at: string | null;
  accounts_refreshed_at: string | null;
  last_error: string | null;
  default_history_months: number;
  max_daily_history_months: number;
  max_history_months: number;
  accounts: AdAccount[];
  conversion_event_options?: ConversionEventOption[];
}

/** Same shape as the Google Ads connection; logins are Facebook logins. */
export type AdConnection = GoogleAdsConnection;

export interface AccountChoice {
  customer_id: string;
  selected: boolean;
  history_months: number;
  /** Confirms taking the account (and its history) from another workspace. */
  move?: boolean;
}

export interface Organization {
  id: string;
  name: string;
  role: Role;
  account_type: AccountType;
  onboarding_complete: boolean;
  workspaces: Workspace[];
}

export interface Me {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  organizations: Organization[];
}

export type SyncState = "waiting" | "importing" | "partial" | "up_to_date" | "attention";
export type RecentState = "current" | "updating" | "behind" | "failed" | "blocked" | "waiting";
export type HistoryState = "complete" | "importing" | "incomplete" | "paused" | "failed" | "waiting";

export interface ReportCoverage {
  report: string;
  title: string;
  kind: string;
  applies: boolean;
  requested_from: string;
  first_date: string | null;
  last_date: string | null;
  last_synced_at: string | null;
  state: HistoryState | "not_applicable";
}

export interface FailedJob {
  id: string;
  report: string;
  title: string;
  kind: string;
  date_from: string;
  date_to: string;
  finished_at: string | null;
  error: string | null;
}

export interface AccountSync {
  customer_id: string;
  platform?: AdPlatform;
  name: string | null;
  currency_code: string | null;
  time_zone: string | null;
  history_months: number;
  state: SyncState;
  recent: { state: RecentState; detail: string };
  history: { state: HistoryState; detail: string; paused: boolean; complete_reports: number; applicable_reports: number };
  failed_jobs: FailedJob[];
  progress: number;
  target_from: string;
  data_from: string | null;
  data_to: string | null;
  last_synced_at: string | null;
  last_attempt_at?: string | null;
  queued: number;
  running: number;
  failed: number;
  errors: string[];
  reports: ReportCoverage[];
}

export interface SyncStatus {
  workspace_id: string;
  can_manage: boolean;
  connection: string | null;
  summary: { state: SyncState | "none"; importing: boolean; message: string };
  operations_today: number;
  operation_limit: number;
  next_run_at?: string | null;
  accounts: AccountSync[];
}

export interface ReportInfo {
  name: string;
  title: string;
  kind: "entity" | "daily" | "monthly";
}

export type Num = number | null;

export interface Change {
  current: Num;
  previous: Num;
  change: Num;
  change_pct: Num;
}

export interface DataQuality {
  status: "complete" | "partial" | "outdated" | "pending" | "unavailable";
  warnings: string[];
  last_synced_at: string | null;
}

export interface EnvelopeAccount {
  id: string;
  name: string | null;
  currency: string | null;
  time_zone: string | null;
  platform?: AdPlatform;
}

export interface Envelope<R, T = unknown> {
  period: { start: string; end: string };
  previous_period?: { start: string; end: string };
  accounts?: EnvelopeAccount[];
  totals_by_currency?: Record<string, unknown>[] | null;
  currency: string | null;
  results: R[];
  totals: T | null;
  data_quality: DataQuality;
  warnings: string[];
  /** Summary only: latest day with any activity, given when the period has none. */
  last_activity?: string | null;
  /** Ranked lists only: counts over every matching row. */
  total_rows?: number;
  facets?: Facets;
}

export interface Facets {
  converting: number;
  non_converting: number;
  /** null when rows are in different currencies. */
  non_converting_cost: Num;
  by_match_type?: Record<string, { count: number; cost: Num; conversions: Num }>;
  by_status?: Record<string, number>;
}

export type MetricRow = Record<string, string | number | null> & {
  account: string;
  currency: string | null;
};

export interface SummaryRow {
  account: string;
  account_name: string | null;
  currency: string | null;
  [metric: string]: Change | string | null;
}

export type MetricQuery = {
  start: string;
  end: string;
  account?: string;
} & Record<string, string | undefined>;

export interface AiConnection {
  id: string;
  app_name: string;
  client_host: string | null;
  scopes: string[];
  created_at: string;
  last_used_at: string | null;
}

export interface AiConnections {
  mcp_url: string;
  connections: AiConnection[];
}

// ---------- Shopify (backend getmatics/integrations/shopify, metrics/sales.py) ----------

export type ShopifySyncState = "importing_history" | "refreshing" | "up_to_date" | "needs_attention" | "needs_reconnect" | "error" | "disconnected";

export interface ShopifyStore {
  id: string;
  shop_domain: string;
  name: string | null;
  currency_code: string | null;
  time_zone: string | null;
  status: "connected" | "needs_reconnect" | "error" | "disconnected";
  sync_state: ShopifySyncState;
  last_error: string | null;
  connected_at: string | null;
  history_months: number;
  history_done: boolean;
  history_from: string | null;
  orders_synced_at: string | null;
  products_synced_at: string | null;
  orders: number;
  /** Imported but left out of sales figures: cancelled, and test orders unless included. */
  excluded_orders: number;
  /** Test orders (not cancelled) among the imported orders. */
  test_orders: number;
  /** Store setting: count Shopify test orders in sales figures. */
  include_test_orders: boolean;
  first_order: string | null;
  last_order: string | null;
  products: number;
  variants: number;
  variants_with_cost: number;
  customers_count: number | null;
}

export interface ShopifyConnection {
  workspace_id: string;
  configured: boolean;
  missing_settings: string[];
  can_manage: boolean;
  can_delete_data: boolean;
  max_history_months: number;
  stores: ShopifyStore[];
}

export interface StoreTotals {
  orders: number;
  gross_sales: number;
  discounts: number;
  refunds: number;
  net_sales: number;
  shipping: number;
  tax: number;
  average_order_value: number | null;
  units: number;
  customers: number;
  new_customers: number;
  returning_customers: number;
  returning_order_share: number | null;
  product_cost: number | null;
  cost_coverage: number | null;
}

export interface StoreBlended {
  ad_spend: number | null;
  total_roas: number | null;
  cost_per_new_customer: number | null;
  ad_spend_share_of_sales: number | null;
  estimated_profit: number | null;
  estimated_margin?: number | null;
}

export type ProfitLineKey = "net_sales" | "product_cost" | "ad_spend" | "shipping_income" | "shipping_cost" | "payment_fees" | "fixed_costs";

/** Estimated profit (backend metrics/profit.py): signed lines that add up to it. */
export interface StoreProfit {
  status: "ok" | "needs_product_costs" | "importing" | "before_store_history" | "ad_spend_left_out";
  /** More than 10% of product sales use the owner's average margin. */
  rough: boolean;
  estimated_profit: number | null;
  /** Before the fixed monthly costs. */
  profit_from_orders: number | null;
  margin: number | null;
  lines: { key: ProfitLineKey; amount: number }[];
  included: Partial<Record<"product_cost" | "ad_spend" | "shipping" | "payment_fees" | "fixed_costs", { status: "yes" | "partial" | "no"; since?: string }>>;
  basis: string | null;
  product_cost_shares?: { shopify: number; average_margin: number };
  store_history_from?: string;
  previous_estimated_profit: number | null;
  previous_profit_from_orders: number | null;
  not_comparable: string | null;
  products_without_cost: { product: string; net_sales: number }[];
}

export type CostKind = "payment_fee" | "shipping" | "fixed_monthly" | "average_margin";

/** A cost the owner entered; start_date null = from the beginning. */
export interface CostEntry {
  kind: CostKind;
  start_date: string | null;
  amount: number | null;
  percent: number | null;
}

export interface BusinessCosts {
  items: (CostEntry & { currency: string })[];
  store_currencies: string[];
  can_edit: boolean;
}

export interface StoreProduct {
  product: string;
  units: number;
  orders: number;
  net_sales: number;
  product_cost: number | null;
  gross_profit: number | null;
  margin: number | null;
  cost_known: boolean;
}

export interface StoreSalesCurrency {
  currency: string;
  totals: StoreTotals;
  previous: StoreTotals;
  blended: StoreBlended;
  previous_blended: StoreBlended;
  profit: StoreProfit;
  top_products: StoreProduct[];
  channels: { source: string; orders: number; sales: number }[];
  daily?: { date: string; orders: number; net_sales: number; refunds: number; ad_spend: number }[];
}

export interface StoreSales {
  period: { start: string; end: string };
  previous_period: { start: string; end: string };
  source: string;
  connected: boolean;
  stores: { name: string; shop_domain: string; currency: string | null; status: string; history_complete: boolean; last_synced_at: string | null; customers_count: number | null }[];
  currencies: StoreSalesCurrency[];
  warnings: string[];
}

export type SummaryPage = "overview" | "advertising" | "sales" | "website";

/** A page's intelligence summary (metrics/summary.py): rule-based, no model call. */
export interface PageSummary {
  page: SummaryPage;
  status: "ok" | "no_data" | "needs_source" | "mixed_currency";
  tone: "bad" | "warn" | "good" | "neutral";
  headline: string;
  body: string;
  highlight: { label: string; value: string; note: string; tone?: PageSummary["tone"] } | null;
  rows: { label: string; value: string; tab: string }[];
  notes: string[];
  action: { tab: string } | null;
}

export interface AskAnswer {
  source: "ai" | "built_in" | "none";
  answer: string | null;
  matched_question?: string;
  details: { label: string; value: string; change?: number | null }[];
  related: { question: string; answer: string }[];
  suggestions?: string[];
  period: { start: string; end: string } | null;
  deeper: string;
  notes: string[];
  remaining_today: number | null;
  /** What is left on the Free plan; null on other plans. */
  credits?: Credits | null;
}

// ---------- Google Analytics 4 and Search Console (backend integrations/google_web, metrics/web.py) ----------

export type WebProduct = "analytics" | "search_console";
export type WebSyncState = "importing_history" | "refreshing" | "up_to_date" | "needs_attention" | "needs_reconnect" | "error" | "disconnected";

export interface WebLogin {
  id: string;
  product: WebProduct;
  email: string | null;
  status: "connected" | "needs_reconnect" | "error" | "disconnected";
  connected_at: string | null;
  last_error: string | null;
  can_manage: boolean;
}

export interface WebSource {
  id: string;
  product: WebProduct;
  external_id: string;
  name: string | null;
  account_name: string | null;
  currency_code: string | null;
  time_zone: string | null;
  login_email: string | null;
  status: "connected" | "needs_reconnect" | "error" | "disconnected";
  sync_state: WebSyncState;
  last_error: string | null;
  history_months: number;
  max_history_months: number;
  history_done: boolean;
  history_from: string | null;
  synced_at: string | null;
  days: number;
  first_day: string | null;
  last_day: string | null;
}

export interface WebSources {
  workspace_id: string;
  /** False: switched off for this person on this server (until Google verifies the scopes). */
  enabled: boolean;
  configured: boolean;
  can_manage: boolean;
  logins: WebLogin[];
  sources: WebSource[];
}

export interface WebAvailable {
  login_id: string;
  email: string | null;
  items: { id: string; name?: string | null; account_name?: string | null; permission?: string | null; added: boolean }[];
  error: string | null;
}

export interface GaTotals {
  sessions: number;
  engaged_sessions: number;
  engagement_rate: number | null;
  new_users: number;
  page_views?: number;
  key_events: number;
  key_events_per_session: number | null;
  transactions: number;
  revenue: number;
  avg_engagement_seconds_per_session?: number | null;
  days?: number;
}

export interface GaRow extends GaTotals {
  name: string;
}

export interface GaProperty {
  name: string;
  property_id: string;
  account_name: string | null;
  currency: string | null;
  time_zone: string | null;
  status: string;
  history_complete: boolean;
  last_synced_at: string | null;
  totals: GaTotals;
  previous: GaTotals;
  channels: GaRow[];
  sources: GaRow[];
  landing_pages: GaRow[];
  daily?: (GaTotals & { day: string; total_users: number })[];
}

export interface GscTotals {
  clicks: number;
  impressions: number;
  ctr: number | null;
  position: number | null;
  days?: number;
}

export interface GscSite {
  name: string;
  site_url: string;
  status: string;
  history_complete: boolean;
  last_synced_at: string | null;
  latest_day_with_data: string | null;
  totals: GscTotals;
  previous: GscTotals;
  queries: (GscTotals & { name: string })[];
  pages: (GscTotals & { name: string })[];
  daily?: (GscTotals & { day: string })[];
}

export interface WebsiteSummary {
  period: { start: string; end: string };
  previous_period: { start: string; end: string };
  analytics: { source: string; connected: boolean; properties: GaProperty[] };
  search: { source: string; connected: boolean; sites: GscSite[] };
  warnings: string[];
}

/** Monthly client report (backend metrics/client_report.py). */
export interface Figure {
  value: number | null;
  previous: number | null;
  change_pct: number | null;
}

export interface ReportBranding {
  name: string | null;
  default_name: string | null;
  logo: string | null;
  color: string | null;
  contact: string | null;
  is_set: boolean;
}

export interface ReportNotes {
  summary: string | null;
  next_steps: string | null;
  updated_at: string | null;
}

export type AdFigure = "cost" | "impressions" | "clicks" | "ctr" | "avg_cpc" | "conversions" | "conversion_rate" | "cost_per_conversion" | "conversions_value" | "roas";

export interface ClientReport {
  workspace: { id: string; name: string; organization_id: string };
  month: string;
  period: { start: string; end: string };
  previous_period: { start: string; end: string };
  complete: boolean;
  branding: ReportBranding;
  notes: ReportNotes;
  can_edit: boolean;
  can_brand: boolean;
  sales: {
    currency: string;
    figures: Record<
      "net_sales" | "orders" | "average_order_value" | "new_customers" | "returning_customers" | "refunds" | "ad_spend" | "total_roas" | "cost_per_new_customer",
      Figure
    >;
    daily: { date: string; net_sales: number; orders: number }[];
    products: { name: string; units: number; orders: number; net_sales: number }[];
  }[];
  ads: {
    currency: string | null;
    /** null when accounts use different currencies; no conversions when platforms are mixed. */
    totals: Partial<Record<AdFigure, Figure>> | null;
    platforms: { platform: string; name: string; currency: string | null; figures: Record<AdFigure, Figure> }[];
    daily: { date: string; cost: number; clicks: number; conversions?: number }[] | null;
    campaigns: { name: string; platform: string; currency: string | null; cost: number | null; conversions: number | null; cost_per_conversion: number | null; conversions_value: number | null; roas: number | null }[];
    campaign_count: number;
  } | null;
  website: {
    analytics: { name: string; figures: Record<"sessions" | "new_users" | "engagement_rate" | "key_events", Figure>; channels: { name: string; sessions: number }[] }[];
    search: { name: string; figures: Record<"clicks" | "impressions" | "ctr" | "position", Figure>; queries: { name: string; clicks: number; position: number | null }[] }[];
  } | null;
  highlights: string[];
  checks: string[];
}

export class NotSignedIn extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const send = () =>
    fetch(path, {
      ...init,
      credentials: "same-origin",
      headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    });
  let res = await send();
  // A proxy or tunnel in front of the app can drop a request (502-504). Reads are
  // safe to repeat once; changes are not retried.
  if ([502, 503, 504].includes(res.status) && (init?.method ?? "GET") === "GET") {
    await new Promise((r) => setTimeout(r, 500));
    res = await send();
  }
  if (res.status === 401) throw new NotSignedIn();
  if (res.status === 204) return undefined as T;
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    // FastAPI validation errors arrive as a list; show the first message.
    const detail =
      typeof body.detail === "string"
        ? body.detail
        : Array.isArray(body.detail) && typeof body.detail[0]?.msg === "string"
          ? body.detail[0].msg.replace(/^Value error, /, "")
          : "Something went wrong.";
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

function fixesUrl(workspaceId: string, f: FixFilter, path = "") {
  const q = new URLSearchParams(Object.entries(f).filter((e): e is [string, string] => Boolean(e[1]))).toString();
  return `/api/workspaces/${encodeURIComponent(workspaceId)}/fixes${path}${q ? `?${q}` : ""}`;
}

function billingUrl(workspaceId: string, path = "") {
  return `/api/workspaces/${encodeURIComponent(workspaceId)}/billing${path}`;
}

function googleAds(workspaceId: string, platform: AdPlatform = "google_ads") {
  return `/api/workspaces/${encodeURIComponent(workspaceId)}/${platform === "meta_ads" ? "meta-ads" : "google-ads"}`;
}

export const api = {
  me: () => request<Me>("/api/me"),
  createOrganization: (
    name: string,
    opts: { workspace_name?: string; account_type?: AccountType; profile?: Partial<Profile>; onboarding_complete?: boolean } = {},
  ) =>
    request<Organization>("/api/organizations", {
      method: "POST",
      body: JSON.stringify({ name, ...opts }),
    }),
  updateOrganization: (organizationId: string, body: { name?: string; account_type?: AccountType; onboarding_complete?: boolean }) =>
    request<Organization>(`/api/organizations/${organizationId}`, { method: "PATCH", body: JSON.stringify(body) }),
  reportBranding: (organizationId: string) => request<ReportBranding>(`/api/organizations/${organizationId}/report-branding`),
  saveReportBranding: (organizationId: string, body: Pick<ReportBranding, "name" | "logo" | "color" | "contact">) =>
    request<ReportBranding>(`/api/organizations/${organizationId}/report-branding`, { method: "PUT", body: JSON.stringify(body) }),
  clientReport: (workspaceId: string, month: string) =>
    request<ClientReport>(`/api/workspaces/${encodeURIComponent(workspaceId)}/client-report?month=${month}`),
  saveReportNotes: (workspaceId: string, body: { month: string; summary: string | null; next_steps: string | null }) =>
    request<ReportNotes>(`/api/workspaces/${encodeURIComponent(workspaceId)}/client-report/notes`, { method: "PUT", body: JSON.stringify(body) }),
  createWorkspace: (organizationId: string, name: string, profile?: Partial<Profile>) =>
    request<Workspace>(`/api/organizations/${organizationId}/workspaces`, {
      method: "POST",
      body: JSON.stringify({ name, profile }),
    }),
  updateWorkspace: (workspaceId: string, body: Partial<Profile> & { name?: string }) =>
    request<Workspace>(`/api/workspaces/${encodeURIComponent(workspaceId)}`, { method: "PATCH", body: JSON.stringify(body) }),
  workspaceTeam: (workspaceId: string) => request<Team>(`/api/workspaces/${encodeURIComponent(workspaceId)}/team`),
  organizationTeam: (organizationId: string) => request<Team>(`/api/organizations/${organizationId}/team`),
  invite: (workspaceId: string, email: string, role: string) =>
    request<Invitation>(`/api/workspaces/${encodeURIComponent(workspaceId)}/invitations`, {
      method: "POST",
      body: JSON.stringify({ email, role }),
    }),
  inviteAdmin: (organizationId: string, email: string) =>
    request<Invitation>(`/api/organizations/${organizationId}/invitations`, { method: "POST", body: JSON.stringify({ email }) }),
  resendInvitation: (id: string) => request<Invitation>(`/api/invitations/${id}/resend`, { method: "POST" }),
  revokeInvitation: (id: string) => request<void>(`/api/invitations/${id}/revoke`, { method: "POST" }),
  pendingInvitations: () => request<PendingInvitation[]>("/api/invitations/pending"),
  acceptInvitation: (body: { id?: string; token?: string }) =>
    request<{ organization_id: string; workspace_id: string | null }>("/api/invitations/accept", {
      method: "POST",
      body: JSON.stringify(body),
    }),
  setWorkspaceRole: (workspaceId: string, userId: string, role: string) =>
    request<TeamMember>(`/api/workspaces/${encodeURIComponent(workspaceId)}/members/${userId}`, {
      method: "PUT",
      body: JSON.stringify({ role }),
    }),
  removeFromWorkspace: (workspaceId: string, userId: string) =>
    request<void>(`/api/workspaces/${encodeURIComponent(workspaceId)}/members/${userId}`, { method: "DELETE" }),
  setOrgRole: (organizationId: string, userId: string, role: "admin" | "member") =>
    request<TeamMember>(`/api/organizations/${organizationId}/members/${userId}`, { method: "PUT", body: JSON.stringify({ role }) }),
  removeFromOrganization: (organizationId: string, userId: string) =>
    request<void>(`/api/organizations/${organizationId}/members/${userId}`, { method: "DELETE" }),
  overview: (organizationId: string) => request<AgencyOverview>(`/api/organizations/${organizationId}/overview`),
  archivedWorkspaces: (organizationId: string) => request<Workspace[]>(`/api/organizations/${organizationId}/archived-workspaces`),
  archiveWorkspace: (workspaceId: string) => request<Workspace>(`/api/workspaces/${encodeURIComponent(workspaceId)}/archive`, { method: "POST" }),
  restoreWorkspace: (workspaceId: string) => request<Workspace>(`/api/workspaces/${encodeURIComponent(workspaceId)}/restore`, { method: "POST" }),
  workspace: (workspaceId: string) =>
    request<Workspace>(`/api/workspaces/${encodeURIComponent(workspaceId)}`),
  googleAds: (workspaceId: string, platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(googleAds(workspaceId, platform)),
  metaAds: (workspaceId: string) => request<AdConnection>(googleAds(workspaceId, "meta_ads")),
  refreshGoogleAds: (workspaceId: string, platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId, platform)}/refresh`, {
      method: "POST",
    }),
  saveGoogleAdsAccounts: (workspaceId: string, accounts: AccountChoice[], platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId, platform)}/accounts`, {
      method: "PUT",
      body: JSON.stringify({ accounts }),
    }),
  disconnectGoogleLogin: (workspaceId: string, loginId: string, platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId, platform)}/logins/${encodeURIComponent(loginId)}`, { method: "DELETE" }),
  deleteAccountData: (workspaceId: string, customerId: string, confirm: string, platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId, platform)}/accounts/${encodeURIComponent(customerId)}/delete-data`, {
      method: "POST",
      body: JSON.stringify({ confirm }),
    }),
  keepAccountHere: (workspaceId: string, customerId: string, platform: AdPlatform = "google_ads") =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId, platform)}/accounts/${encodeURIComponent(customerId)}/keep-here`, { method: "POST" }),
  /** Meta: which events count as conversions for one ad account (re-imports its history). */
  setMetaConversionEvents: (workspaceId: string, accountId: string, events: string[]) =>
    request<AdConnection>(`${googleAds(workspaceId, "meta_ads")}/accounts/${encodeURIComponent(accountId)}/conversion-events`, {
      method: "PUT",
      body: JSON.stringify({ events }),
    }),
  syncStatus: (workspaceId: string) =>
    request<SyncStatus>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/sync`,
    ),
  syncNow: (workspaceId: string) =>
    request<SyncStatus>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/sync`,
      {
        method: "POST",
      },
    ),
  retrySyncJob: (workspaceId: string, jobId: string) =>
    request<SyncStatus>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/sync/jobs/${encodeURIComponent(jobId)}/retry`,
      { method: "POST" },
    ),
  setHistoryPaused: (workspaceId: string, account: string, paused: boolean) =>
    request<SyncStatus>(`/api/workspaces/${encodeURIComponent(workspaceId)}/sync/history`, {
      method: "POST",
      body: JSON.stringify({ account, paused }),
    }),
  aiConnections: (workspaceId: string) =>
    request<AiConnections>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/ai-connections`,
    ),
  revokeAiConnection: (connectionId: string) =>
    request<void>(`/api/ai-connections/${encodeURIComponent(connectionId)}`, {
      method: "DELETE",
    }),
  reports: (workspaceId: string) =>
    request<ReportInfo[]>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/reports`,
    ),
  exportUrl: (
    workspaceId: string,
    report: string,
    params: { start?: string; end?: string; account?: string },
  ) => {
    const q = new URLSearchParams(
      Object.entries(params).filter((e): e is [string, string] =>
        Boolean(e[1]),
      ),
    );
    const qs = q.toString();
    return `/api/workspaces/${encodeURIComponent(workspaceId)}/reports/${report}/export${qs ? `?${qs}` : ""}`;
  },
  metrics: <E>(workspaceId: string, path: string, params: MetricQuery) => {
    const q = new URLSearchParams(
      Object.entries(params).filter((e): e is [string, string] =>
        Boolean(e[1]),
      ),
    );
    return request<E>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/metrics/${path}?${q}`,
    );
  },
  ask: (workspaceId: string, body: { question: string; page: string; start?: string; end?: string; account?: string[]; history?: { question: string; answer: string; source: "ai" | "built_in" }[] }) =>
    request<AskAnswer>(`/api/workspaces/${encodeURIComponent(workspaceId)}/ask`, { method: "POST", body: JSON.stringify(body) }),
  billing: (workspaceId: string) => request<Billing>(billingUrl(workspaceId)),
  billingRefresh: (workspaceId: string, checkout?: string) =>
    request<Billing>(billingUrl(workspaceId, "/refresh"), { method: "POST", body: JSON.stringify({ checkout }) }),
  billingCheckout: (workspaceId: string, interval: BillingInterval) =>
    request<{ url: string }>(billingUrl(workspaceId, "/checkout"), { method: "POST", body: JSON.stringify({ interval }) }),
  /** Only for plans paid through Shopify; Stripe has its own page. */
  billingCancel: (workspaceId: string) => request<Billing>(billingUrl(workspaceId, "/cancel"), { method: "POST" }),
  billingPortal: (workspaceId: string, action: "manage" | "cancel" | "card" | BillingInterval) =>
    request<{ url: string }>(billingUrl(workspaceId, "/portal"), { method: "POST", body: JSON.stringify({ action }) }),
  fixes: (workspaceId: string, filter: FixFilter) => request<FixList>(fixesUrl(workspaceId, filter)),
  actOnFix: (workspaceId: string, filter: FixFilter, key: string, action: "done" | "dismissed") =>
    request<FixList>(fixesUrl(workspaceId, filter), { method: "POST", body: JSON.stringify({ key, action }) }),
  restoreFix: (workspaceId: string, filter: FixFilter, id: string) =>
    request<FixList>(fixesUrl(workspaceId, filter, `/${encodeURIComponent(id)}`), { method: "DELETE" }),
  askStatus: (workspaceId: string) =>
    request<{ ai: boolean; remaining_today: number | null; deeper: string; credits?: Credits | null }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/ask`),
  targets: (workspaceId: string) =>
    request<Targets>(`/api/workspaces/${encodeURIComponent(workspaceId)}/targets`),
  goalProgress: (workspaceId: string) =>
    request<GoalProgress>(`/api/workspaces/${encodeURIComponent(workspaceId)}/goals/progress`),
  conversionOutcomes: (workspaceId: string) =>
    request<ConversionOutcomes>(`/api/workspaces/${encodeURIComponent(workspaceId)}/conversion-outcomes`),
  saveConversionOutcomes: (workspaceId: string, items: { account: string; conversion_action_id: number; outcome: Outcome }[]) =>
    request<ConversionOutcomes>(`/api/workspaces/${encodeURIComponent(workspaceId)}/conversion-outcomes`, {
      method: "PUT",
      body: JSON.stringify({ items }),
    }),
  saveTargets: (workspaceId: string, body: TargetsIn) =>
    request<Targets>(`/api/workspaces/${encodeURIComponent(workspaceId)}/targets`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Asks Google and Meta whether this workspace's logins still work. */
  checkConnections: (workspaceId: string) =>
    request<{ changed: boolean }>(`/api/workspaces/${encodeURIComponent(workspaceId)}/connections/check`, { method: "POST" }),
  googleAdsConnectUrl: (workspaceId: string) =>
    `/integrations/google-ads/connect?workspace_id=${encodeURIComponent(workspaceId)}`,
  metaAdsConnectUrl: (workspaceId: string) =>
    `/integrations/meta-ads/connect?workspace_id=${encodeURIComponent(workspaceId)}`,
  adsConnectUrl: (workspaceId: string, platform: AdPlatform = "google_ads") =>
    `/integrations/${platform === "meta_ads" ? "meta-ads" : "google-ads"}/connect?workspace_id=${encodeURIComponent(workspaceId)}`,
  shopify: (workspaceId: string) => request<ShopifyConnection>(`/api/workspaces/${encodeURIComponent(workspaceId)}/shopify`),
  /** setup: connecting during onboarding, so Shopify sends the user back into the setup flow. */
  shopifyConnectUrl: (workspaceId: string, shop: string, setup = false) =>
    `/integrations/shopify/connect?workspace_id=${encodeURIComponent(workspaceId)}&shop=${encodeURIComponent(shop)}${setup ? "&setup=true" : ""}`,
  updateShopifyStore: (workspaceId: string, storeId: string, changes: { history_months?: number; include_test_orders?: boolean }) =>
    request<ShopifyConnection>(`/api/workspaces/${encodeURIComponent(workspaceId)}/shopify/stores/${storeId}`, {
      method: "PUT",
      body: JSON.stringify(changes),
    }),
  syncShopifyStore: (workspaceId: string, storeId: string) =>
    request<ShopifyConnection>(`/api/workspaces/${encodeURIComponent(workspaceId)}/shopify/stores/${storeId}/sync`, { method: "POST" }),
  disconnectShopifyStore: (workspaceId: string, storeId: string, deleteData = false) =>
    request<ShopifyConnection>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/shopify/stores/${storeId}${deleteData ? "?delete_data=true" : ""}`,
      { method: "DELETE" },
    ),
  costs: (workspaceId: string) => request<BusinessCosts>(`/api/workspaces/${encodeURIComponent(workspaceId)}/costs`),
  /** Replaces every cost of this currency. */
  saveCosts: (workspaceId: string, currency: string, items: CostEntry[]) =>
    request<BusinessCosts>(`/api/workspaces/${encodeURIComponent(workspaceId)}/costs`, {
      method: "PUT",
      body: JSON.stringify({ currency, items }),
    }),
  sales: (workspaceId: string, start: string, end: string, products = 10, compare: "previous" | "year" = "previous") =>
    request<StoreSales>(
      `/api/workspaces/${encodeURIComponent(workspaceId)}/sales?start=${start}&end=${end}&products=${products}&compare=${compare}`,
    ),
  webSources: (workspaceId: string) => request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources`),
  webConnectUrl: (workspaceId: string, product: WebProduct) =>
    `/integrations/google/connect?workspace_id=${encodeURIComponent(workspaceId)}&product=${product}`,
  webAvailable: (workspaceId: string, product: WebProduct) =>
    request<WebAvailable[]>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources/available?product=${product}`),
  addWebSource: (workspaceId: string, body: { product: WebProduct; login_id: string; external_id: string; history_months: number }) =>
    request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources`, { method: "POST", body: JSON.stringify(body) }),
  updateWebSource: (workspaceId: string, sourceId: string, history_months: number) =>
    request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources/${sourceId}`, {
      method: "PUT",
      body: JSON.stringify({ history_months }),
    }),
  syncWebSource: (workspaceId: string, sourceId: string) =>
    request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources/${sourceId}/sync`, { method: "POST" }),
  removeWebSource: (workspaceId: string, sourceId: string) =>
    request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources/${sourceId}`, { method: "DELETE" }),
  disconnectWebLogin: (workspaceId: string, loginId: string) =>
    request<WebSources>(`/api/workspaces/${encodeURIComponent(workspaceId)}/web-sources/logins/${loginId}`, { method: "DELETE" }),
  website: (workspaceId: string, start: string, end: string, limit = 10) =>
    request<WebsiteSummary>(`/api/workspaces/${encodeURIComponent(workspaceId)}/website?start=${start}&end=${end}&limit=${limit}`),
};

// ---------- insights (rule-based; see backend getmatics/metrics/insights.py) ----------

export type Severity = "critical" | "warning" | "opportunity" | "info" | "good" | "none";

export type Confidence = "high" | "medium" | "low";
export type Basis = "target" | "account_average" | "previous_period" | "threshold" | "observed";

export interface InsightImpact {
  kind: "observed_spend" | "estimated_excess" | "opportunity";
  amount: number | null;
  text: string;
}

/** One alert or recommendation, with the evidence fields the guidelines require. */
export interface InsightRecord {
  id: string;
  severity: Severity;
  title: string;
  detail: string;
  why: string;
  explanation: string;
  action: string | null;
  metrics: string[];
  evidence: { label: string; value: string; status?: string }[];
  entity: { type: string; id?: number | string | null; name: string; account?: string; status?: string | null; bidding_strategy?: string | null };
  period: { start: string; end: string };
  impact: InsightImpact | null;
  source: string;
  confidence: Confidence;
  basis: Basis;
  target: { name: string; label: string; value: number } | null;
  limitations: string[];
  link: { tab: string; [k: string]: unknown } | null;
  items: { label: string; detail: string }[];
}

// ---------- fix this week (backend getmatics/metrics/fixes.py) ----------

export interface FixFilter {
  account?: string;
  platform?: string;
}

export interface Fix {
  key: string;
  kind: "tracking" | "campaign_zero" | "campaign_low" | "search_terms" | "keywords" | "products" | "raise_budget";
  account: string;
  /** Given when the list covers several ad accounts. */
  account_name: string | null;
  platform: AdPlatform;
  currency: string | null;
  title: string;
  detail: string;
  action: string;
  /** Money at stake; null when nothing is being lost (room to grow). */
  amount: number | null;
  amount_note: string;
  confidence: Confidence;
  items: { label: string; value: string }[];
  campaign: number | null;
}

export type FixState = "checking" | "worked" | "partly" | "not_yet" | "unclear" | "unavailable";

export interface SavedFix {
  id: string;
  account_name: string | null;
  title: string;
  amount: number | null;
  amount_note: string;
  currency: string | null;
  acted_on: string;
}

export type FixResult = SavedFix & { result: { state: FixState; detail: string; check_on: string | null; days: number; may_change: boolean } };

export interface FixList {
  status: "ok" | "no_data" | "mixed_currency";
  window: { start: string; end: string };
  fixes: Fix[];
  more: number;
  results: FixResult[];
  dismissed: SavedFix[];
  notes: string[];
  can_edit: boolean;
}

export type InsightAlert = InsightRecord;
export type Recommendation = InsightRecord;

export interface InsightCampaign {
  account: string;
  account_name: string | null;
  campaign_id: number | null;
  campaign: string;
  channel: string | null;
  status: string;
  active: boolean;
  bidding_strategy: string | null;
  cost: number;
  clicks: number;
  conversions: number;
  conversions_value: number;
  roas: number | null;
  cost_per_conversion: number | null;
  share_of_spend: number;
  search_budget_lost_impression_share: number | null;
  verdict: "top" | "wasting" | "ok" | "unknown";
  issue: "no_conversions" | "below_target" | "below_average" | null;
  label: string | null;
  confidence: Confidence;
  severity: Severity;
  budget_limited: boolean;
  wasted: number;
  reasons: string[];
}

export type Objective = "not_set" | "sales" | "leads" | "traffic" | "awareness";

export type PrimaryOutcome = "purchase" | "lead" | "call" | "form" | "signup" | "any";
export type Outcome = "purchase" | "lead" | "call" | "form" | "signup" | "other" | "ignore";

export interface TargetsIn {
  objective: Objective;
  currency: string | null;
  target_roas: number | null;
  target_cpa: number | null;
  monthly_budget: number | null;
  min_conversions: number;
  primary_outcome?: PrimaryOutcome | null;
  target_cpl?: number | null;
  monthly_leads?: number | null;
  monthly_conversions?: number | null;
  monthly_conversion_value?: number | null;
  monthly_revenue?: number | null;
  growth_pct?: number | null;
  monthly_clicks?: number | null;
  target_cpc?: number | null;
}

export interface Targets extends TargetsIn {
  is_set: boolean;
  updated_at: string | null;
  can_edit: boolean;
  objectives: Record<Objective, string>;
  primary_outcomes: Record<PrimaryOutcome, string>;
}

export type GoalState = "on_track" | "at_risk" | "off_track" | "unavailable" | "no_data";

export interface GoalLine {
  key: string;
  label: string;
  unit: "money" | "count" | "ratio" | "pct";
  target: number;
  actual: number | null;
  projected: number | null;
  higher_is_better: boolean;
  state: GoalState;
  reason: string | null;
  basis: "month_to_date" | "projected" | "vs_same_days_last_month";
}

export interface GoalProgress {
  is_set: boolean;
  objective: Objective;
  primary_outcome: PrimaryOutcome | null;
  currency: string | null;
  target_currency: string | null;
  period: { start: string; end: string; days_elapsed: number; days_in_month: number } | null;
  outcomes_mapped: boolean;
  leads: number | null;
  lines: GoalLine[];
}

export interface ConversionActionOutcome {
  account: string;
  account_name: string | null;
  conversion_action_id: string;
  name: string | null;
  google_category: string | null;
  status: string | null;
  counted_in_conversions: boolean | null;
  outcome: Outcome;
  saved: boolean;
  conversions: number;
  conversions_value: number;
}

export interface ConversionOutcomes {
  mapped: boolean;
  can_edit: boolean;
  actions: ConversionActionOutcome[];
  outcomes: Record<Outcome, string>;
  period?: { start: string; end: string };
}

export interface QuestionDetail {
  label: string;
  value: string;
  sub?: string;
  change?: number | null;
  severity?: Severity;
}

export interface InsightQuestion {
  id: string;
  section: string;
  question: string;
  status: "answered" | "partial" | "unavailable";
  priority: Severity;
  answer: string | null;
  details: QuestionDetail[];
  missing: string[];
  hint: string | null;
  note: string | null;
}

export interface Insights {
  /** The ad platform these insights were asked for; null or absent for all of them. */
  platform?: AdPlatform | null;
  status: "ok" | "no_data" | "mixed_currency";
  accounts: { id: string; name: string | null; currency: string | null }[];
  currency: string | null;
  period: { start: string; end: string };
  previous_period: { start: string; end: string };
  last_activity?: string | null;
  headline: {
    cost: number;
    conversions: number;
    conversions_value: number;
    roas: number | null;
    cost_per_conversion: number | null;
    value_tracking: boolean;
    changes: Record<string, number | null>;
    spend_without_conversions: number;
    spend_without_conversions_share: number | null;
    estimated_excess: number;
    threshold_note: string | null;
    summary: string;
  } | null;
  sample: { conversions: number; minimum: number; enough: boolean; note: string; lag_days: number } | null;
  judged_against?: "target" | "account_average";
  target_used?: { name: string; label: string; value: number } | null;
  suggested_period?: { start: string; end: string } | null;
  alerts: InsightAlert[];
  metric_flags: Record<string, { severity: Severity; reason: string; alert: string }>;
  campaigns: {
    top: InsightCampaign[];
    wasting: InsightCampaign[];
    history: { campaign: string; campaign_id: number | null; account: string; status: string; cost: number; conversions: number }[];
    count: number;
  };
  recommendations: Recommendation[];
  questions: InsightQuestion[];
  summaries?: Record<SummaryPage, PageSummary>;
  sources: { id: string; name: string; connected: boolean; hint: string }[];
  rules: string[];
  data_quality: DataQuality;
  warnings: string[];
  /** On the Free plan: findings shown and left out, and questions left out. */
  limited?: { shown: number; hidden: number; questions: number };
}

// ---------- agency overview (backend getmatics/metrics/portfolio.py) ----------
export interface ClientKpi {
  key: "roas" | "cpl" | "cpc" | "cpm" | "cpa";
  label: string;
  unit: "ratio" | "money";
  higher_is_better: boolean;
  value: number | null;
  reason: string | null;
  target: number | null;
  state: GoalState | null;
}

export interface ClientRow {
  id: string;
  name: string;
  role: string | null;
  objective: Objective;
  connection: GoogleAdsStatus;
  accounts: number;
  currency: string | null;
  mixed_currency: boolean;
  spend: number | null;
  spend_previous: number | null;
  period: { start: string; end: string; days_elapsed: number; days_in_month: number } | null;
  kpi: ClientKpi | null;
  goals: Record<GoalState, number>;
  last_synced_at: string | null;
  data_to: string | null;
  importing: boolean;
  plan?: Plan;
}

export interface AgencyOverview {
  organization: { id: string; name: string | null; account_type: AccountType | null; can_manage: boolean };
  clients: ClientRow[];
  spend_by_currency: { currency: string; spend: number; clients: number }[];
}
