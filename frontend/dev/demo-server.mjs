// Demo server for the portal: serves the built portal (out/) with a fake API, so every
// screen and the whole onboarding flow can be clicked through without WorkOS, Google or
// Postgres. Numbers come from a fixed, seeded fixture that includes problems on purpose
// (a campaign spending with no conversions, one with low ROAS).
//
//   npm run build && node dev/demo-server.mjs           # starts at onboarding (new user)
//   DEMO=ready node dev/demo-server.mjs                  # starts with imported data
//   DEMO=ready DEMO_SHOPIFY=1 node dev/demo-server.mjs   # ... plus a connected Shopify store
//   (DEMO_SHOPIFY=importing: the store's history is still importing)
//   DEMO=ready DEMO_WEB=1 node dev/demo-server.mjs       # ... plus Google Analytics and Search Console
//   (DEMO_DROP=1 with DEMO_SHOPIFY and DEMO_WEB: fewer visits and orders in the last 30 days)
//   DEMO=ready DEMO_META=1 node dev/demo-server.mjs      # ... plus a Meta Ads account
//   DEMO=ready DEMO_BRAND=1 node dev/demo-server.mjs     # ... plus report branding (logo, color)
//   DEMO=ready DEMO_FIXES=1 node dev/demo-server.mjs     # ... plus finished fixes with results
//   DEMO=ready DEMO_SHOPIFY=1 DEMO_COSTS=1 ...           # ... with "Your costs" filled in
//   (DEMO_COSTS=missing: most products have no cost per item in Shopify)
//   DEMO=ready DEMO_PLAN=free node dev/demo-server.mjs   # ... on the Free plan, or DEMO_PLAN=pro
//   DEMO_PAY=shopify with DEMO_PLAN: the workspace has a store, so Pro is paid through Shopify
//   (DEMO_ROLE and DEMO=agency work with it: other workspaces then need Pro)
//   open http://localhost:4000
//
// Development only. Nothing here is used by the real app.

import { createServer } from "node:http";
import { readFile, stat } from "node:fs/promises";
import { extname, join, normalize } from "node:path";
import { fileURLToPath } from "node:url";
import { spawn, spawnSync } from "node:child_process";

const ROOT = fileURLToPath(new URL("../out/", import.meta.url));
const PORT = Number(process.env.PORT ?? 4000);
// DEMO_LOST=google,meta,shopify,web: these logins turn out to be removed when the page
// checks its connections (Shopify: a second store lost its access from the start).
const LOST = (process.env.DEMO_LOST ?? "").split(",").filter(Boolean);
const SCENARIO = process.env.DEMO ?? "new";
const IMPORT_SECONDS = Number(process.env.IMPORT_SECONDS ?? 45);
// DEMO_STALE=1: last import 3 days ago (shows the "Data may be out of date" state).
const STALE = process.env.DEMO_STALE === "1";

// ---------- fixture ----------

let seed = 7;
const rand = () => ((seed = (seed * 16807) % 2147483647) - 1) / 2147483646;
const DAY = 86_400_000;
const today = new Date(new Date().toISOString().slice(0, 10) + "T00:00:00Z");
const iso = (d) => d.toISOString().slice(0, 10);
const addDays = (s, n) => iso(new Date(Date.parse(s + "T00:00:00Z") + n * DAY));

const ACCOUNTS = [
  { customer_id: "512-883-2001", name: "Northwind Agency (MCC)", is_manager: true, level: 0 },
  { customer_id: "431-220-9184", name: "Northwind Outdoor US", level: 1 },
  { customer_id: "431-220-7712", name: "Northwind Outdoor Canada", level: 1 },
  { customer_id: "431-220-5530", name: "Northwind Outlet", level: 1 },
  { customer_id: "690-114-0021", name: "Old test account", level: 1, is_test_account: true },
];

const CAMPAIGNS = [
  ["431-220-9184", 101, "Search – Brand", "SEARCH", 140, 0.11, 7.5],
  ["431-220-9184", 102, "Search – Hiking boots", "SEARCH", 260, 0.045, 4.1],
  ["431-220-9184", 103, "PMax – All products", "PERFORMANCE_MAX", 420, 0.032, 3.6],
  ["431-220-9184", 104, "Display – Prospecting", "DISPLAY", 120, 0, 0],
  ["431-220-7712", 201, "Search – Brand CA", "SEARCH", 60, 0.1, 6.8],
  ["431-220-7712", 202, "Shopping – Tents", "SHOPPING", 150, 0.03, 1.2],
  ["431-220-5530", 301, "PMax – Clearance", "PERFORMANCE_MAX", 180, 0.04, 3.9],
  ["431-220-5530", 302, "Search – Outlet deals", "SEARCH", 90, 0.05, 2.9],
];

// Shown with DEMO_META=1 (see "Meta Ads" below).
const META_ACCOUNT = { customer_id: "101010101010101", name: "Northwind Outdoor (Meta)" };
const META_CAMPAIGNS = [
  [META_ACCOUNT.customer_id, 901, "Advantage+ – Best sellers", "OUTCOME_SALES", 170, 0.035, 4.4],
  [META_ACCOUNT.customer_id, 902, "Retargeting – Cart visitors", "OUTCOME_SALES", 60, 0.06, 5.2],
  [META_ACCOUNT.customer_id, 903, "Reels – New audience", "OUTCOME_TRAFFIC", 45, 0, 0],
];

const HISTORY_DAYS = 400;
const dropped = (daysAgo) => (process.env.DEMO_DROP === "1" && daysAgo <= 30 ? 0.76 : 1);
const FACTS = []; // { date, account, campaign_id, impressions, clicks, cost, conversions, conversions_value }
// Meta rows come second, so the Google figures are the same with and without them.
for (const campaigns of [CAMPAIGNS, META_CAMPAIGNS]) for (let i = HISTORY_DAYS; i >= 1; i--) {
  const date = addDays(iso(today), -i);
  const dow = new Date(date + "T00:00:00Z").getUTCDay();
  const weekly = [0.82, 1.05, 1.08, 1.04, 1.0, 0.94, 0.78][dow];
  const growth = 0.7 + 0.3 * ((HISTORY_DAYS - i) / HISTORY_DAYS);
  for (const [account, id, , , budget, cvr, aov] of campaigns) {
    const noise = 0.8 + rand() * 0.4;
    // Shopping – Tents got a bigger budget last month while converting worse.
    const surge = i <= 30 && id === 202 ? 1.9 : 1;
    const cost = budget * weekly * growth * noise * surge;
    const cpc = 0.9 + rand() * 0.6;
    const clicks = Math.round(cost / cpc);
    const impressions = Math.round(clicks / (0.025 + rand() * 0.03));
    // Display spends with no conversions; Shopping – Tents converts poorly lately.
    const late = i < 45 && id === 202 ? 0.5 : 1;
    const conversions = Math.round(clicks * cvr * late * (0.85 + rand() * 0.3) * 100) / 100;
    const value = Math.round(conversions * aov * cpc * 12 * (0.9 + rand() * 0.2) * 100) / 100;
    FACTS.push({ date, account, campaign_id: id, impressions, clicks, cost: Math.round(cost * 100) / 100, conversions, conversions_value: value });
  }
}


// ---------- Meta Ads (DEMO_META=1) ----------
const META_DEMO = process.env.DEMO_META === "1";
// DEMO_META=available: Meta Ads can be connected but is not yet.
const META_CONFIGURED = META_DEMO || process.env.DEMO_META === "available";
const META_EVENTS = [
  ["purchase", "Purchases", true], ["lead", "Leads", true], ["messaging", "Messaging conversations", false], ["complete_registration", "Registrations", false],
  ["add_to_cart", "Adds to cart", false], ["initiate_checkout", "Checkouts started", false], ["subscribe", "Subscriptions", false], ["contact", "Contacts", false],
].map(([key, label, d]) => ({ key, label, default: d }));
const metaState = {};
function metaOf(ws) {
  metaState[ws] ??= META_DEMO
    ? { status: "connected", connected_at: addDays(iso(today), -12) + "T09:00:00Z", accounts: [
        { ...META_ACCOUNT, business_name: null, level: 0, selected: true, history_months: 12, conversion_events: null },
        { customer_id: "202020202020202", name: "Lakeside Cafe", business_name: "Bright Ads Studio", level: 1, selected: false, history_months: 6, conversion_events: null },
      ] }
    : { status: "not_connected", connected_at: null, accounts: [] };
  return metaState[ws];
}
function metaOut(ws) {
  const m = metaOf(ws);
  return {
    workspace_id: ws, organization_id: orgOf(ws).id, platform: "meta_ads", configured: META_CONFIGURED, missing_settings: META_CONFIGURED ? [] : ["META_APP_ID", "META_APP_SECRET", "META_CONFIG_ID"],
    can_manage: CAPS.manage.includes(DEMO_ROLE), status: m.status, google_email: null, connected_at: m.connected_at, accounts_refreshed_at: m.connected_at, last_error: null,
    default_history_months: 6, max_daily_history_months: 37, max_history_months: 37,
    logins: m.status === "not_connected" ? [] : [{ id: "meta-login", google_email: "Sam Rivera (1029384756)", status: m.status, connected_at: m.connected_at, accounts_refreshed_at: m.connected_at, last_error: null, can_manage: true, expires_at: addDays(iso(today), 48) + "T09:00:00Z" }],
    conversion_event_options: META_EVENTS,
    accounts: m.accounts.map((a) => ({
      customer_id: a.customer_id, name: a.name, currency_code: "USD", time_zone: "America/New_York", is_manager: false, is_test_account: false, google_status: "ACTIVE",
      manager_customer_id: a.business_name ? "77001" : null, level: a.level, accessible: true, selectable: true, selected: a.selected, history_months: a.history_months,
      other_workspace_id: null, other_workspace_name: null, other_selected: false, also_in: [], google_email: null, business_name: a.business_name, conversion_events: a.conversion_events,
    })),
  };
}
function withMeta(ws, out) {
  const picked = metaOf(ws).accounts.filter((a) => a.selected);
  if (!picked.length || !out.accounts.length) return out;
  const tmpl = out.accounts[0];
  const reports = ["campaign_daily", "ad_group_daily", "ad_daily", "conversion_action_daily", "device_daily", "country_daily", "platform_daily"].map((r) => ({ ...tmpl.reports[0], report: r, title: { platform_daily: "Facebook / Instagram by day" }[r] ?? (tmpl.reports.find((x) => x.report === r)?.title ?? r), applies: true, state: tmpl.reports[0].state }));
  const rows = picked.map((a) => ({ ...tmpl, platform: "meta_ads", customer_id: a.customer_id, name: a.name, history_months: a.history_months, failed: 0, failed_jobs: [], reports, history: { ...tmpl.history, complete_reports: reports.length, applicable_reports: reports.length } }));
  return { ...out, accounts: [...out.accounts.map((x) => ({ ...x, platform: "google_ads" })), ...rows] };
}

// ---------- state ----------

const user = { id: "u1", email: "demo@example.com", first_name: "Sam", last_name: "Rivera" };
const state = { orgs: [], workspaces: {}, conns: {}, imports: {} };

function newConn() {
  return {
    status: "not_connected",
    google_email: null,
    connected_at: null,
    accounts_refreshed_at: null,
    last_error: null,
    accounts: ACCOUNTS.map((a) => ({ ...a, selected: false, history_months: 6 })),
  };
}

// DEMO_ROLE=viewer|client_viewer|analyst|manager shows the portal as that role.
const DEMO_ROLE = process.env.DEMO_ROLE ?? "owner";
const CAPS = {
  read: ["owner", "admin", "manager", "analyst", "viewer", "client_viewer"],
  export: ["owner", "admin", "manager", "analyst"],
  ai: ["owner", "admin", "manager", "analyst"],
  view_integrations: ["owner", "admin", "manager", "analyst", "viewer"],
  view_team: ["owner", "admin", "manager", "analyst", "viewer"],
  manage: ["owner", "admin", "manager"],
  invite: ["owner", "admin", "manager"],
};
const caps = (role) => Object.keys(CAPS).filter((c) => CAPS[c].includes(role)).sort();
const PROFILE = { website: null, industry: null, business_model: null, country: null, currency: null, time_zone: null };
const team = {
  members: [
    { user_id: "u1", email: "demo@example.com", name: "Sam Rivera", role: "owner", org_role: "owner", workspaces: [], is_you: true },
    { user_id: "u2", email: "priya@northwind.example", name: "Priya Shah", role: "manager", org_role: "member", workspaces: [], is_you: false },
    { user_id: "u3", email: "leo@northwind.example", name: "Leo Park", role: "analyst", org_role: "member", workspaces: [], is_you: false },
    { user_id: "u4", email: "owner@client.example", name: null, role: "client_viewer", org_role: "member", workspaces: [], is_you: false },
  ],
  invitations: [
    { id: "inv0", email: "maya@northwind.example", role: "viewer", workspace_id: "ws1", workspace_name: "Northwind Outdoor", status: "pending", created_at: new Date(Date.now() - 3 * 86_400_000).toISOString(), expires_at: new Date(Date.now() + 11 * 86_400_000).toISOString(), emailed: true },
  ],
};
function invOut(i, withLink) {
  return { ...i, link: withLink ? `http://localhost:4000/app/invite/?token=demo-${i.id}` : null };
}

function createOrg(name, opts = {}) {
  const org = {
    id: `org${state.orgs.length + 1}`,
    name,
    role: DEMO_ROLE === "owner" || DEMO_ROLE === "admin" ? DEMO_ROLE : "member",
    account_type: opts.account_type ?? "business",
    onboarding_complete: opts.onboarding_complete ?? true,
    workspaces: [],
  };
  state.orgs.push(org);
  createWs(org, opts.workspace_name || name, opts.profile);
  return org;
}
function createWs(org, name, profile) {
  const ws = { id: `ws${Object.keys(state.workspaces).length + 1}`, organization_id: org.id, name, ...PROFILE, ...(profile ?? {}), role: DEMO_ROLE, capabilities: caps(DEMO_ROLE) };
  org.workspaces.push(ws.id);
  state.workspaces[ws.id] = ws;
  state.conns[ws.id] = newConn();
  return ws;
}

if (SCENARIO === "ready") {
  const org = createOrg("Northwind Outdoor");
  const ws = state.workspaces[org.workspaces[0]];
  const c = state.conns[ws.id];
  Object.assign(c, { status: "connected", google_email: "ads@northwind.example", connected_at: addDays(iso(today), -20) + "T09:12:00Z", accounts_refreshed_at: new Date(Date.now() - 3 * 3600e3).toISOString() });
  for (const a of c.accounts) if (!a.is_manager && !a.is_test_account) Object.assign(a, { selected: true, history_months: 12 });
  state.imports[ws.id] = Date.now() - IMPORT_SECONDS * 1000 * 10;
  const eu = createWs(org, "Northwind EU");
  // Google logins belong to the organization: the second workspace shares it.
  Object.assign(state.conns[eu.id], { status: c.status, google_email: c.google_email, connected_at: c.connected_at, accounts_refreshed_at: c.accounts_refreshed_at });
  // DEMO_DUP=1: one account imported in both workspaces (from before one account = one workspace).
  if (process.env.DEMO_DUP) Object.assign(state.conns[eu.id].accounts.find((a) => !a.is_manager), { selected: true, history_months: 12 });
}

// DEMO=agency: an agency with several clients in different states (agency overview).
if (SCENARIO === "agency") {
  const org = createOrg("Bright Ads Studio", { account_type: "agency", workspace_name: "Northwind Outdoor" });
  const h = (hours) => new Date(Date.now() - hours * 3600e3).toISOString();
  const yday = addDays(iso(today), -1);
  const clients = [
    { name: "Northwind Outdoor", status: "connected", demo: { objective: "sales", currency: "USD", spend: 13293, prev: 12100, kpi: ["roas", "ROAS (Google-reported)", "ratio", true, 2.33, null, 2.5, "at_risk"], goals: { on_track: 3, at_risk: 2, off_track: 1, unavailable: 1, no_data: 0 }, synced: h(2), alerts: { critical: 1, warning: 2 } } },
    { name: "Harbor Dental", status: "connected", demo: { objective: "leads", currency: "USD", spend: 4210, prev: 4480, kpi: ["cpl", "Cost per lead", "money", false, 38.6, null, 45, "on_track"], goals: { on_track: 2, at_risk: 0, off_track: 0, unavailable: 0, no_data: 0 }, synced: h(3), alerts: { critical: 0, warning: 0 } } },
    { name: "Velo City Bikes", status: "connected", demo: { objective: "traffic", currency: "EUR", spend: 2875, prev: 2310, kpi: ["cpc", "Cost per click", "money", false, 0.41, null, null, null], goals: { on_track: 0, at_risk: 0, off_track: 0, unavailable: 0, no_data: 0 }, synced: h(1), alerts: { critical: 0, warning: 1 } } },
    { name: "Pine & Co Legal", status: "needs_reconnect", demo: { objective: "leads", currency: "USD", spend: 1980, prev: 2600, kpi: ["cpl", "Cost per lead", "money", false, null, "Map conversion actions to count leads.", 120, "unavailable"], goals: { on_track: 0, at_risk: 0, off_track: 0, unavailable: 2, no_data: 0 }, synced: h(52), alerts: { critical: 0, warning: 1 } } },
    { name: "Maple Street Cafe", status: "not_connected", demo: null },
  ];
  clients.forEach((c, i) => {
    const ws = i === 0 ? state.workspaces[org.workspaces[0]] : createWs(org, c.name);
    state.conns[ws.id].status = c.status;
    ws.demo = c.demo ? { ...c.demo, data_to: yday } : null;
  });
  const old = createWs(org, "Summit Ski Rentals");
  old.archived_at = addDays(iso(today), -40) + "T10:00:00Z";
}

function clientRow(id) {
  const ws = state.workspaces[id];
  const d = ws.demo;
  const base = { id, name: ws.name, role: DEMO_ROLE, plan: planOf(id), objective: d?.objective ?? "not_set", connection: state.conns[id].status, accounts: d ? 1 : 0, currency: d?.currency ?? null, mixed_currency: false, importing: false };
  if (!d) return { ...base, spend: null, spend_previous: null, period: null, kpi: null, goals: { on_track: 0, at_risk: 0, off_track: 0, unavailable: 0, no_data: 0 }, last_synced_at: null, data_to: null };
  const [key, label, unit, higher, value, reason, target, st] = d.kpi;
  return { ...base, spend: d.spend, spend_previous: d.prev, period: null, kpi: { key, label, unit, higher_is_better: higher, value, reason, target, state: st }, goals: d.goals, last_synced_at: d.synced, data_to: d.data_to };
}

// ---------- helpers ----------

const progressOf = (wsId) => {
  const started = state.imports[wsId];
  if (!started) return 0;
  return Math.min(100, ((Date.now() - started) / (IMPORT_SECONDS * 1000)) * 100);
};

// DEMO_PLAN: the first workspace's plan. Without it billing is off, as in the real app.
const DEMO_PLAN = process.env.DEMO_PLAN;
const bought = {}; // workspace id -> how often it is paid
const cancelled = {};
let weeklyLeft = Number(process.env.DEMO_CREDITS ?? 5);
let earned = Number(process.env.DEMO_EARNED ?? 0);
if (DEMO_PLAN === "pro") bought.ws1 = "year";
function planOf(id) {
  const name = !DEMO_PLAN ? "off" : bought[id] ? "pro" : id === "ws1" ? "free" : "locked";
  return { name, full: name === "off" || name === "pro" };
}
const demoCredits = () => ({ weekly: 5, weekly_left: weeklyLeft, earned, resets_on: addDays(iso(today), 7 - ((today.getUTCDay() + 6) % 7)) });
function billingOut(id) {
  const plan = planOf(id);
  const end = addDays(iso(today), bought[id] === "year" ? 340 : 21) + "T09:00:00Z";
  const admin = DEMO_ROLE === "owner" || DEMO_ROLE === "admin";
  return {
    plan,
    credits: DEMO_PLAN ? demoCredits() : null,
    referral: DEMO_PLAN && DEMO_ROLE === "owner" ? { link: "https://app.getmatics.com/r/k3Vq8LmZx2A", credits_each: 25, joined: 3, paid: 1 } : null,
    can_manage: admin,
    can_pay: Boolean(DEMO_PLAN),
    provider: process.env.DEMO_PAY === "shopify" ? "shopify" : "stripe",
    store: process.env.DEMO_PAY === "shopify" ? "Harbor Outfitters" : null,
    test_mode: Boolean(DEMO_PLAN) && !process.env.DEMO_LIVE,
    currency: "USD",
    prices: { month: 19.99, year: 179.88 },
    subscription: bought[id] ? { status: process.env.DEMO_PAST_DUE ? "past_due" : "active", interval: bought[id], period_end: end, ends_at: cancelled[id] ? end : null } : null,
  };
}

function wsOut(id) {
  const ws = state.workspaces[id];
  return { ...ws, google_ads_status: state.conns[id].status, plan: planOf(id) };
}

const orgOf = (wsId) => state.orgs.find((o) => o.workspaces.includes(wsId));
const siblings = (wsId) => orgOf(wsId).workspaces.filter((w) => w !== wsId);
const selectedIn = (wsId, cid) => state.conns[wsId].accounts.some((a) => a.customer_id === cid && a.selected);

function connOut(id) {
  const c = state.conns[id];
  const internal = CAPS.view_integrations.includes(DEMO_ROLE);
  const others = siblings(id);
  return {
    workspace_id: id,
    organization_id: orgOf(id).id,
    logins:
      internal && c.status !== "not_connected"
        ? [{ id: "login1", google_email: c.google_email, status: c.status, connected_at: c.connected_at, accounts_refreshed_at: c.accounts_refreshed_at, last_error: null, can_manage: DEMO_ROLE === "owner" || DEMO_ROLE === "admin" }]
        : [],
    configured: true,
    missing_settings: [],
    can_manage: CAPS.manage.includes(DEMO_ROLE),
    default_history_months: 6,
    max_daily_history_months: 37,
    max_history_months: 48,
    ...c,
    accounts: c.accounts.map((a) => ({
      customer_id: a.customer_id,
      name: a.name,
      currency_code: a.is_manager ? null : "USD",
      time_zone: "America/New_York",
      is_manager: !!a.is_manager,
      is_test_account: !!a.is_test_account,
      google_status: "ENABLED",
      manager_customer_id: a.level ? "512-883-2001" : null,
      level: a.level,
      accessible: true,
      selectable: !a.is_manager,
      selected: a.selected,
      history_months: a.history_months,
      ...(() => {
        const other = others.find((w) => selectedIn(w, a.customer_id));
        return a.selected
          ? { also_in: others.filter((w) => selectedIn(w, a.customer_id)).map((w) => state.workspaces[w].name), other_workspace_id: null, other_workspace_name: null, other_selected: false }
          : { also_in: [], other_workspace_id: other ?? null, other_workspace_name: other ? state.workspaces[other].name : null, other_selected: !!other };
      })(),
      google_email: internal ? c.google_email : null,
    })),
  };
}

const REPORTS = [
  ["campaign_daily", "Campaigns by day", "daily"],
  ["ad_group_daily", "Ad groups by day", "daily"],
  ["ad_daily", "Ads by day", "daily"],
  ["keyword_daily", "Keywords by day", "daily"],
  ["search_term_daily", "Search terms by day", "daily"],
  ["device_daily", "Devices by day", "daily"],
  ["country_daily", "Countries by day", "daily"],
  ["hour_daily", "Hours by day", "daily"],
  ["asset_group_daily", "Asset groups by day", "daily"],
  ["product_daily", "Products by day", "daily"],
  ["campaign_monthly", "Campaigns by month", "monthly"],
  ["campaigns", "Campaigns", "entity"],
  ["ad_groups", "Ad groups", "entity"],
  ["ads", "Ads", "entity"],
  ["keywords", "Keywords", "entity"],
  ["conversion_actions", "Conversion actions", "entity"],
  ["asset_groups", "Asset groups", "entity"],
];

function selected(wsId) {
  return state.conns[wsId].accounts.filter((a) => a.selected);
}

function importedFrom(wsId, a) {
  const p = progressOf(wsId) / 100;
  const days = Math.round(a.history_months * 30.4);
  return addDays(iso(today), -Math.max(3, Math.round(days * p)));
}

// Demo sync extras: once imported, the second account shows a failed history import
// (retry clears it) and the history import can be paused and resumed.
const syncExtras = {};
function extras(wsId) {
  return (syncExtras[wsId] ??= { retried: false, paused: {} });
}

function syncOut(wsId) {
  const p = progressOf(wsId);
  const done = p >= 100;
  const ex = extras(wsId);
  const accounts = selected(wsId).map((a, i) => {
    const ap = Math.min(100, p * (1 - i * 0.12) + (done ? 100 : 0));
    const from = importedFrom(wsId, a);
    const to = addDays(iso(today), -1);
    const target = addDays(iso(today), -Math.round(a.history_months * 30.4));
    const failing = done && i === 1 && !ex.retried;
    const paused = Boolean(ex.paused[a.customer_id]);
    const reports = REPORTS.filter((r) => r[2] !== "entity").map(([report, title, kind], ri) => {
      const has = ap > ri * 9;
      const short = (failing || paused) && report === "keyword_daily";
      const applies = !(report === "asset_group_daily" && i === 1);
      return {
        report,
        title,
        kind,
        applies,
        requested_from: target,
        first_date: has ? (short ? addDays(to, -89) : from) : null,
        last_date: has ? to : null,
        last_synced_at: has ? new Date().toISOString() : null,
        state: !applies ? "not_applicable" : short ? (failing ? "failed" : "paused") : ap >= 100 ? "complete" : has ? "importing" : "waiting",
      };
    });
    const applicable = reports.filter((r) => r.applies);
    const complete = applicable.filter((r) => r.state === "complete").length;
    const failed_jobs = failing
      ? [{ id: "job-kw-1", report: "keyword_daily", title: "Keyword performance", kind: "backfill", date_from: addDays(to, -270), date_to: addDays(to, -90), finished_at: new Date(Date.now() - 3600e3).toISOString(), error: "Google Ads API error (HTTP 500: INTERNAL_ERROR)" }]
      : [];
    const history = ap < 100
      ? { state: p > 0 ? "importing" : "waiting", detail: p > 0 ? `${complete} of ${applicable.length} reports reach the start date; importing.` : "Starts after the first recent import." }
      : failing
        ? { state: "failed", detail: "1 history import failed. Retry them below." }
        : paused
          ? { state: "paused", detail: `Paused at ${complete} of ${applicable.length} reports. Recent data keeps syncing.` }
          : { state: "complete", detail: `Every report reaches the requested start date (${a.history_months} months).` };
    const recent = p > 0 ? (ap < 100 && p < 30 ? { state: "updating", detail: "Refreshing the latest days." } : { state: "current", detail: "The latest days are imported." }) : { state: "waiting", detail: "Nothing has been imported yet." };
    const acctState = failing ? "attention" : p === 0 ? "waiting" : ap < 100 ? "importing" : paused ? "partial" : "up_to_date";
    return {
      customer_id: a.customer_id,
      name: a.name,
      currency_code: "USD",
      time_zone: "America/New_York",
      history_months: a.history_months,
      state: acctState,
      recent,
      history: { ...history, paused, complete_reports: complete, applicable_reports: applicable.length },
      progress: Math.round(ap),
      target_from: target,
      data_from: p > 0 ? from : null,
      data_to: p > 0 ? to : null,
      last_synced_at: p > 0 ? new Date(Date.now() - (done ? (STALE ? 72 : 2) * 3600e3 : 60e3)).toISOString() : null,
      last_attempt_at: failed_jobs.length ? new Date(Date.now() - 25 * 60e3).toISOString() : null,
      queued: ap >= 100 ? 0 : 6,
      running: ap >= 100 ? 0 : 1,
      failed: failed_jobs.length,
      errors: failed_jobs.map((f) => `${f.title}: ${f.error}`),
      failed_jobs,
      reports,
    };
  });
  const order = ["attention", "waiting", "importing", "partial", "up_to_date"];
  const worst = accounts.length ? accounts.map((a) => a.state).sort((x, y) => order.indexOf(x) - order.indexOf(y))[0] : "none";
  const n = accounts.filter((a) => a.state === worst).length;
  const of = `${n} of ${accounts.length} account${accounts.length === 1 ? "" : "s"}`;
  const message = { attention: `${of} ${n === 1 ? "needs" : "need"} attention.`, waiting: `${of} waiting for the first import.`, importing: `Importing: ${of}.`, partial: `${of}: recent data or history is incomplete.`, up_to_date: "Recent data is current and history is complete.", none: "No ad accounts selected." }[worst];
  return {
    workspace_id: wsId,
    can_manage: true,
    connection: state.conns[wsId].status,
    summary: { state: worst, importing: accounts.some((a) => a.state === "importing" || a.state === "waiting"), message },
    operations_today: Math.round(19 * selected(wsId).length * Math.min(1, p / 100 + 0.2)),
    operation_limit: 15000,
    next_run_at: new Date(Date.now() + 3.4 * 3600e3).toISOString(),
    accounts,
  };
}

// ---------- metrics ----------

const sum = (rows) => rows.reduce((s, r) => ({ impressions: s.impressions + r.impressions, clicks: s.clicks + r.clicks, cost: s.cost + r.cost, conversions: s.conversions + r.conversions, conversions_value: s.conversions_value + r.conversions_value }), { impressions: 0, clicks: 0, cost: 0, conversions: 0, conversions_value: 0 });
const r2 = (v) => (v === null ? null : Math.round(v * 100) / 100);
const div = (a, b) => (b ? a / b : null);
function derive(s) {
  return {
    impressions: s.impressions,
    clicks: s.clicks,
    cost: r2(s.cost),
    conversions: r2(s.conversions),
    conversions_value: r2(s.conversions_value),
    ctr: div(s.clicks, s.impressions) === null ? null : Math.round(div(s.clicks, s.impressions) * 1e4) / 1e4,
    avg_cpc: r2(div(s.cost, s.clicks)),
    conversion_rate: div(s.conversions, s.clicks) === null ? null : Math.round(div(s.conversions, s.clicks) * 1e4) / 1e4,
    cost_per_conversion: r2(div(s.cost, s.conversions)),
    roas: r2(div(s.conversions_value, s.cost)),
  };
}

function scope(wsId, q) {
  const google = selected(wsId).map((a) => ({ ...a, platform: "google_ads" }));
  const metaAccounts = google.length ? metaOf(wsId).accounts.filter((a) => a.selected).map((a) => ({ ...a, platform: "meta_ads" })) : [];
  const accounts = [...google, ...metaAccounts].filter((a) => (!q.account || q.account === a.customer_id) && (!q.platform || q.platform === a.platform));
  const ids = new Set(accounts.map((a) => a.customer_id));
  const yesterday = addDays(iso(today), -1);
  const start = q.start ?? addDays(yesterday, -29);
  const end = q.end ?? yesterday;
  const from = Object.fromEntries(accounts.map((a) => [a.customer_id, importedFrom(wsId, a)]));
  const camp = q.campaign_id ? Number(q.campaign_id) : null;
  const rows = (s, e) => FACTS.filter((f) => ids.has(f.account) && f.date >= s && f.date <= e && f.date >= from[f.account] && (camp === null || f.campaign_id === camp));
  return { accounts, start, end, rows, compare: q.compare ?? "previous" };
}

function envelope(sc, results, totals, extra = {}) {
  return {
    period: { start: sc.start, end: sc.end },
    accounts: sc.accounts.map((a) => ({ id: a.customer_id, name: a.name, currency: "USD", time_zone: "America/New_York", platform: a.platform })),
    currency: "USD",
    results,
    totals,
    data_quality: { status: "complete", warnings: [], last_synced_at: new Date(Date.now() - 2 * 3600e3).toISOString() },
    warnings: [],
    ...extra,
  };
}

const change = (a, b) => ({ current: a, previous: b, change: a !== null && b !== null ? r2(a - b) : null, change_pct: a !== null && b ? Math.round(((a - b) / b) * 1000) / 10 : null });
const KEYS = ["impressions", "clicks", "cost", "conversions", "conversions_value", "ctr", "avg_cpc", "conversion_rate", "cost_per_conversion", "roas"];

function summary(sc) {
  const days = Math.round((Date.parse(sc.end) - Date.parse(sc.start)) / DAY) + 1;
  const year = (d) => `${Number(d.slice(0, 4)) - 1}${d.slice(4)}`.replace(/-02-29$/, "-02-28");
  const pEnd = sc.compare === "year" ? year(sc.end) : addDays(sc.start, -1);
  const pStart = sc.compare === "year" ? year(sc.start) : addDays(pEnd, -(days - 1));
  const cur = sc.rows(sc.start, sc.end);
  const prev = sc.rows(pStart, pEnd);
  const results = sc.accounts
    .map((a) => {
      const c = cur.filter((r) => r.account === a.customer_id);
      if (!c.length) return null;
      const dc = derive(sum(c));
      const dp = derive(sum(prev.filter((r) => r.account === a.customer_id)));
      return { account: a.customer_id, account_name: a.name, currency: "USD", ...Object.fromEntries(KEYS.map((k) => [k, change(dc[k], prev.length ? dp[k] : null)])) };
    })
    .filter(Boolean);
  const totals = cur.length ? (() => { const dc = derive(sum(cur)); const dp = derive(sum(prev)); return Object.fromEntries(KEYS.map((k) => [k, change(dc[k], prev.length ? dp[k] : null)])); })() : null;
  const lastAct = results.length ? null : FACTS.filter((f) => sc.accounts.some((a) => a.customer_id === f.account)).map((f) => f.date).sort().pop() ?? null;
  return envelope(sc, results, totals, { previous_period: { start: pStart, end: pEnd }, last_activity: lastAct });
}

function bucket(date, g) {
  if (g === "day") return date;
  const d = new Date(date + "T00:00:00Z");
  if (g === "month") return date.slice(0, 8) + "01";
  return addDays(date, -((d.getUTCDay() + 6) % 7));
}

// Search terms cover less than campaigns (Google hides rare terms); keywords only Search.
const LEVEL_SHARE = { campaign: 1, ad_group: 1, keyword: 0.93, search_term: 0.71, product: 1 };
function trend(sc, g, level = "campaign", split = false) {
  const groups = new Map();
  for (const r of sc.rows(sc.start, sc.end)) {
    const ch = [...CAMPAIGNS, ...META_CAMPAIGNS].find((c) => c[1] === r.campaign_id)?.[3];
    if ((level === "keyword" || level === "search_term") && ch !== "SEARCH") continue;
    if (level === "product" && ch !== "SHOPPING" && ch !== "PERFORMANCE_MAX") continue;
    const k = `${bucket(r.date, g)}|${r.account}|${split ? r.campaign_id : ""}`;
    (groups.get(k) ?? groups.set(k, []).get(k)).push(r);
  }
  const results = [...groups.entries()].map(([k, rows]) => {
    const [period, account, cid] = k.split("|");
    return { period, account, ...(split ? { campaign_id: Number(cid) } : {}), currency: "USD", ...derive(scaled(rows, LEVEL_SHARE[level] ?? 1)) };
  });
  results.sort((a, b) => a.period.localeCompare(b.period));
  return envelope(sc, results, null, { granularity: g });
}

const DEVICES = [["MOBILE", 0.6, 0.8], ["DESKTOP", 0.33, 1.45], ["TABLET", 0.07, 0.9]];
const DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const HOUR = Array.from({ length: 24 }, (_, h) => Math.max(0.15, Math.sin(((h - 5) / 24) * Math.PI * 1.6)) + (h === 20 || h === 21 ? 0.35 : 0));
const HOUR_SUM = HOUR.reduce((a, b) => a + b, 0);

function scaled(rows, share, convMul = 1) {
  const s = sum(rows);
  return { impressions: Math.round(s.impressions * share), clicks: Math.round(s.clicks * share), cost: s.cost * share, conversions: s.conversions * share * convMul, conversions_value: s.conversions_value * share * convMul };
}

function breakdown(sc, dim) {
  const rows = sc.rows(sc.start, sc.end);
  let results = [];
  for (const a of sc.accounts) {
    const ar = rows.filter((r) => r.account === a.customer_id);
    if (!ar.length) continue;
    const base = { account: a.customer_id, currency: "USD" };
    if (dim === "device") {
      const norm = DEVICES.reduce((s, d) => s + d[1] * d[2], 0);
      for (const [seg, share, conv] of DEVICES) results.push({ segment: seg, ...base, ...derive(scaled(ar, share, conv / norm)) });
    } else if (dim === "day_of_week") {
      for (let i = 0; i < 7; i++) {
        const dr = ar.filter((r) => (new Date(r.date + "T00:00:00Z").getUTCDay() + 6) % 7 === i);
        if (dr.length) results.push({ segment: DOW[i], ...base, ...derive(sum(dr)) });
      }
    } else if (dim === "hour") {
      HOUR.forEach((w, h) => results.push({ segment: h, ...base, ...derive(scaled(ar, w / HOUR_SUM, h >= 19 && h <= 22 ? 1.3 : 0.92)) }));
    } else if (dim === "platform") {
      if (a.platform !== "meta_ads") continue;
      const names = { facebook: "Facebook", instagram: "Instagram", audience_network: "Audience Network" };
      for (const [seg, share, conv] of [["facebook", 0.38, 1.05], ["instagram", 0.24, 0.9], ["audience_network", 0.04, 0.4]]) {
        results.push({ segment: seg, placement: names[seg], ...base, ...derive(scaled(ar, share, conv)) });
      }
    } else {
      // Where people were: mostly home market, some spill-over that converts worse.
      const home = a.customer_id === "431-220-7712" ? "2124" : "2840";
      const mix = [[home, 0.8, 1.12], ["2826", 0.12, 0.55], ["2036", 0.08, 0.35]];
      for (const [seg, share, conv] of mix) {
        const names = { 2840: ["US", "United States"], 2124: ["CA", "Canada"], 2826: ["GB", "United Kingdom"], 2036: ["AU", "Australia"] }[seg];
        results.push({ segment: seg, country_code: names[0], country_name: names[1], ...base, ...derive(scaled(ar, share, conv)) });
      }
    }
  }
  return envelope(sc, results, rows.length ? derive(sum(rows)) : null, { dimension: dim });
}

const CHILDREN = {
  ad_groups: (c) => [[`${c[2].split("–")[1]?.trim() ?? c[2]} – Core`, 0.62, 1.1], [`${c[2].split("–")[1]?.trim() ?? c[2]} – Broad`, 0.38, 0.8]].map(([n, s, conv], i) => ({ ad_group_id: c[1] * 10 + i, ad_group: n, status: "ENABLED", share: s, conv })),
  keywords: (c) => {
    if (c[3] !== "SEARCH") return [];
    const brand = c[2].includes("Brand");
    const list = brand
      ? [["northwind", "EXACT", 0.34, 9, 1.3], ["northwind outdoor", "EXACT", 0.22, 9, 1.2], ["northwind boots", "PHRASE", 0.16, 8, 1.1], ["northwind store", "PHRASE", 0.12, 8, 1], ["northwind jackets", "BROAD", 0.1, 7, 0.8], ["northwind coupon", "BROAD", 0.06, 5, 0]]
      : [["hiking boots", "EXACT", 0.2, 8, 1.2], ["waterproof hiking boots", "PHRASE", 0.16, 7, 1.1], ["boots for women", "BROAD", 0.12, 5, 0.6], ["trail shoes", "BROAD", 0.1, 4, 0], ["leather walking boots", "PHRASE", 0.09, 6, 0.9], ["best hiking boots", "BROAD", 0.08, 5, 0.7], ["cheap boots", "BROAD", 0.07, 3, 0], ["mountain boots men", "EXACT", 0.06, 7, 1.3], ["boot sale", "BROAD", 0.06, 4, 0], ["hiking footwear", "PHRASE", 0.06, 6, 0.5]];
    return list.map(([k, m, s, qs, conv], i) => ({ criterion_id: c[1] * 100 + i, keyword: k, match_type: m, status: conv === 0 && i % 2 ? "PAUSED" : "ENABLED", ad_group: brand ? "Brand – Core" : i % 2 ? "Hiking boots – Broad" : "Hiking boots – Core", quality_score: qs, share: s, conv }));
  },
  search_terms: (c) => {
    if (c[3] !== "SEARCH") return [];
    const brand = c[2].includes("Brand");
    const list = brand
      ? [["northwind", "EXACT", 0.24, 1.3], ["northwind outdoor", "EXACT", 0.16, 1.2], ["northwind boots", "PHRASE", 0.12, 1.1], ["northwind near me", "PHRASE", 0.06, 0.9], ["northwind returns", "BROAD", 0.05, 0], ["northwind discount code", "BROAD", 0.04, 0]]
      : [["best hiking boots 2026", "BROAD", 0.12, 1], ["hiking boots sale", "PHRASE", 0.1, 1.1], ["waterproof boots men", "EXACT", 0.08, 0.8], ["trail runners vs boots", "BROAD", 0.06, 0], ["free hiking maps", "BROAD", 0.04, 0], ["how to clean hiking boots", "BROAD", 0.04, 0], ["womens hiking boots wide", "PHRASE", 0.05, 1.2], ["boots repair", "BROAD", 0.03, 0], ["mountain boots", "EXACT", 0.05, 1]];
    return list.map(([t, m, s, conv]) => ({ search_term: t, match_type: m, ad_group: brand ? "Brand – Core" : "Hiking boots – Core", share: s * 0.71, conv }));
  },
  ads: (c) => [[`${c[2].split("–")[1]?.trim() ?? c[2]} | Free shipping over $50`, 0.55], [`Shop ${c[2].split("–")[1]?.trim() ?? c[2]} | Northwind Outdoor`, 0.45]].map(([h, s], i) => ({ ad_id: c[1] * 10 + i, ad_group: "Core", ad_type: c[3] === "SEARCH" ? "RESPONSIVE_SEARCH_AD" : c[3] === "DISPLAY" ? "RESPONSIVE_DISPLAY_AD" : "PERFORMANCE_MAX", status: "ENABLED", headlines: JSON.stringify([h, "Gear for every trail"]), final_urls: JSON.stringify(["https://northwind.example/"]), share: s })),
  products: (c) => c[3] === "SHOPPING" || c[3] === "PERFORMANCE_MAX" ? [["Summit 2P Tent", "Northwind", 0.28, 1.1], ["Ridge GTX Boot", "Northwind", 0.24, 1.2], ["Trail 30L Pack", "Northwind", 0.18, 1], ["Alpine Down Jacket", "Northwind", 0.16, 0.9], ["Camp Mug", "Northwind", 0.04, 0], ["Gift Card", "Northwind", 0.03, 0]].map(([t, b, s, conv]) => ({ product_title: t, product_brand: b, share: s, conv })) : [],
  asset_groups: (c) => c[3] === "PERFORMANCE_MAX" ? [["All products", 0.7], ["Bestsellers", 0.3]].map(([n, s]) => ({ asset_group: n, share: s })) : [],
};

function rank(sc, level, q) {
  const rows = sc.rows(sc.start, sc.end);
  let results = [];
  for (const c of [...CAMPAIGNS, ...META_CAMPAIGNS]) {
    if (!sc.accounts.some((a) => a.customer_id === c[0])) continue;
    const cr = rows.filter((r) => r.campaign_id === c[1]);
    if (!cr.length) continue;
    const base = { account: c[0], account_name: [...ACCOUNTS, META_ACCOUNT].find((a) => a.customer_id === c[0]).name, currency: "USD", campaign_id: c[1], campaign: c[2], channel: c[3] };
    if (level === "campaigns") {
      // Brand campaigns run out of budget; generic Search loses rank.
      const is = c[3] !== "SEARCH" ? {} : c[2].includes("Brand") ? { search_budget_lost_impression_share: 0.22, search_rank_lost_impression_share: 0.06 } : { search_budget_lost_impression_share: 0.04, search_rank_lost_impression_share: 0.47 };
      const bidding = { SEARCH: "TARGET_ROAS", PERFORMANCE_MAX: "MAXIMIZE_CONVERSION_VALUE", SHOPPING: "MANUAL_CPC" }[c[3]] ?? "MAXIMIZE_CONVERSIONS";
      results.push({ ...base, status: "ENABLED", bidding_strategy: bidding, daily_budget: c[4], ...is, ...derive(sum(cr)) });
    }
    else for (const { conv, ...ch } of CHILDREN[level]?.(c) ?? []) results.push({ ...base, ...ch, ...derive(scaled(cr, ch.share, conv ?? 1)) });
  }
  if (q.campaign_id) results = results.filter((r) => r.campaign_id === Number(q.campaign_id));
  if (q.name_contains) {
    const n = q.name_contains.toLowerCase();
    results = results.filter((r) => String(r.campaign && level === "campaigns" ? r.campaign : r.search_term ?? r.product_title ?? "").toLowerCase().includes(n));
  }
  const total = results.length ? derive(sum(results.map((r) => ({ ...r, cost: r.cost ?? 0 })))) : null;
  const by = q.sort_by ?? "cost";
  const desc = q.order !== "asc";
  results.sort((a, b) => ((a[by] ?? -Infinity) - (b[by] ?? -Infinity)) * (desc ? -1 : 1));
  const warnings = level === "search_terms" ? ["Google hides low-volume search terms for privacy, so search-term totals are lower than campaign totals."] : [];
  const facets = { converting: 0, non_converting: 0, non_converting_cost: 0 };
  const byMatch = {};
  const byStatus = {};
  for (const r of results) {
    if (r.conversions > 0) facets.converting++;
    else { facets.non_converting++; facets.non_converting_cost = r2(facets.non_converting_cost + r.cost); }
    if (r.match_type) {
      const b = (byMatch[r.match_type] ??= { count: 0, cost: 0, conversions: 0 });
      b.count++; b.cost = r2(b.cost + r.cost); b.conversions = r2(b.conversions + r.conversions);
    }
    if (r.status) byStatus[r.status] = (byStatus[r.status] ?? 0) + 1;
  }
  if (Object.keys(byMatch).length) facets.by_match_type = byMatch;
  if (Object.keys(byStatus).length) facets.by_status = byStatus;
  return { ...envelope(sc, results.slice(0, Number(q.limit ?? 25)), total), total_rows: results.length, warnings, facets };
}

// Insights: the demo gathers the same figures the backend would and runs the real rules
// engine (python -m getmatics.metrics.insights) on them, so previews show real output.
const BACKEND = fileURLToPath(new URL("../../backend/", import.meta.url));

// Workspace targets (same shape as GET /api/workspaces/{id}/targets).
const OBJECTIVES = {
  not_set: "Not set",
  sales: "Online sales (ROAS)",
  leads: "Leads or calls (cost per lead)",
  traffic: "Website traffic",
  awareness: "Awareness",
};
const PRIMARY_OUTCOMES = { purchase: "Purchases", lead: "Leads (forms, calls and lead actions)", call: "Calls", form: "Form submissions", signup: "Sign-ups", any: "Any conversion" };
const GOAL_KEYS = ["primary_outcome", "target_cpl", "monthly_leads", "monthly_conversions", "monthly_conversion_value", "monthly_revenue", "growth_pct", "monthly_clicks", "target_cpc"];
const NO_TARGETS = { objective: "not_set", currency: null, target_roas: null, target_cpa: null, monthly_budget: null, min_conversions: 15, ...Object.fromEntries(GOAL_KEYS.map((k) => [k, null])) };
const targetsState = {};
// DEMO_GOALS=sales|leads: preset goals for the first workspace.
if (process.env.DEMO_GOALS === "sales")
  targetsState.ws1 = { ...NO_TARGETS, objective: "sales", currency: "USD", primary_outcome: "purchase", target_roas: 2.5, target_cpa: 30, monthly_budget: 45000, monthly_conversions: 1500, monthly_conversion_value: 120000, monthly_revenue: 150000, growth_pct: 10, updated_at: new Date().toISOString() };
if (process.env.DEMO_GOALS === "leads")
  targetsState.ws1 = { ...NO_TARGETS, objective: "leads", currency: "USD", primary_outcome: "lead", target_cpl: 70, monthly_leads: 600, monthly_budget: 45000, growth_pct: 10, updated_at: new Date().toISOString() };
const canEditGoals = () => CAPS.manage.includes(DEMO_ROLE);
function targetsOut(ws) {
  const t = targetsState[ws] ?? NO_TARGETS;
  return { ...NO_TARGETS, ...t, is_set: Boolean(targetsState[ws]), updated_at: targetsState[ws]?.updated_at ?? null, can_edit: canEditGoals(), objectives: OBJECTIVES, primary_outcomes: PRIMARY_OUTCOMES };
}

// Conversion actions and their business outcome.
const OUTCOMES = { purchase: "Purchase", lead: "Lead", call: "Call", form: "Form submission", signup: "Sign-up", other: "Other", ignore: "Not a business result" };
const ACTIONS = [
  ["9001", "Purchase (website)", "PURCHASE", "purchase", 1120],
  ["9002", "Contact form", "SUBMIT_LEAD_FORM", "form", 268],
  ["9003", "Calls from ads", "PHONE_CALL_LEAD", "call", 96],
  ["9004", "Add to cart", "ADD_TO_CART", "other", 0],
];
const mappingState = {};
function outcomesOut(ws) {
  const saved = mappingState[ws] ?? {};
  return {
    mapped: Object.keys(saved).length > 0,
    can_edit: canEditGoals(),
    outcomes: OUTCOMES,
    actions: ACTIONS.map(([id, name, cat, suggested, conv]) => ({
      account: "431-220-9184", account_name: "Northwind Outdoor US", conversion_action_id: id, name, google_category: cat, status: "ENABLED",
      counted_in_conversions: cat !== "ADD_TO_CART", outcome: saved[id] ?? suggested, saved: id in saved, conversions: conv, conversions_value: cat === "PURCHASE" ? conv * 68 : 0,
    })),
  };
}
function goalProgressOut(ws) {
  const t = targetsOut(ws);
  const start = iso(today).slice(0, 8) + "01";
  const end = today.getUTCDate() === 1 ? start : addDays(iso(today), -1);
  const elapsed = Number(end.slice(8));
  const daysIn = new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth() + 1, 0)).getUTCDate();
  const pace = daysIn / elapsed;
  const spend = 1477 * elapsed, conv = 50.2 * elapsed, value = 3440 * elapsed, clicks = 1250 * elapsed;
  const mapped = Object.keys(mappingState[ws] ?? {}).length > 0;
  const leads = mapped ? 12.1 * elapsed : null;
  const lines = [];
  const judge = (a, target, higher) => { const r = higher ? a / target : target / a; return r >= 1 ? "on_track" : r >= 0.9 ? "at_risk" : "off_track"; };
  const line = (key, label, unit, target, actual, o = {}) => {
    if (target == null) return;
    const projected = o.projected ?? null;
    const state = o.reason ? "unavailable" : unit === "pct" ? (actual >= target ? "on_track" : actual >= target - 5 ? "at_risk" : "off_track") : judge(projected ?? actual, target, o.higher ?? true);
    lines.push({ key, label, unit, target, actual: o.reason ? null : actual, projected: o.reason ? null : projected, higher_is_better: o.higher ?? true, state, reason: o.reason ?? null, basis: projected != null ? "projected" : "month_to_date" });
  };
  line("monthly_budget", "Spend vs monthly budget", "money", t.monthly_budget, spend, { projected: spend * pace, higher: false });
  line("target_roas", "ROAS (Google-reported value)", "ratio", t.target_roas, value / spend);
  line("target_cpa", "Cost per conversion", "money", t.target_cpa, spend / conv, { higher: false });
  line("target_cpl", "Cost per lead", "money", t.target_cpl, leads ? spend / leads : null, { higher: false, reason: leads == null ? "Map your conversion actions to see leads." : null });
  line("monthly_leads", "Leads this month", "count", t.monthly_leads, leads, { projected: leads == null ? null : leads * pace, reason: leads == null ? "Map your conversion actions to see leads." : null });
  line("monthly_conversions", "Conversions this month", "count", t.monthly_conversions, conv, { projected: conv * pace });
  line("monthly_conversion_value", "Conversion value this month (Google-reported)", "money", t.monthly_conversion_value, value, { projected: value * pace });
  line("monthly_revenue", "Revenue this month", "money", t.monthly_revenue, null, { reason: "Needs verified sales from a store connection (Shopify, coming later). Google's conversion value is not revenue." });
  line("monthly_clicks", "Clicks this month", "count", t.monthly_clicks, clicks, { projected: clicks * pace });
  line("target_cpc", "Cost per click", "money", t.target_cpc, spend / clicks, { higher: false });
  line("growth_pct", `Growth in ${PRIMARY_OUTCOMES[t.primary_outcome ?? "any"].toLowerCase()} vs last month`, "pct", t.growth_pct, 4.8);
  return { is_set: t.is_set, objective: t.objective, primary_outcome: t.primary_outcome, currency: "USD", target_currency: t.currency, period: { start, end, days_elapsed: elapsed, days_in_month: daysIn }, outcomes_mapped: mapped, leads, lines };
}
function targetsForInsights(ws, currency) {
  const t = targetsOut(ws);
  const same = t.currency && t.currency === currency;
  return {
    objective: t.objective,
    min_conversions: t.min_conversions,
    currency: t.currency,
    target_roas: t.target_roas,
    target_cpa: same ? t.target_cpa : null,
    monthly_budget: same ? t.monthly_budget : null,
    currency_mismatch: Boolean(t.currency) && !same && (t.target_cpa !== null || t.monthly_budget !== null),
  };
}

// ---------- Google Analytics 4 and Search Console (DEMO_WEB=1) ----------

const WEB_DEMO = process.env.DEMO_WEB ?? "";
const WEB_DAILY = []; // { date, sessions, engaged, newUsers, totalUsers, keyEvents, tx, revenue, views, engSec, clicks, impressions, posSum }
{
  let sd = 23;
  const r = () => ((sd = (sd * 16807) % 2147483647) - 1) / 2147483646;
  for (let i = HISTORY_DAYS; i >= 0; i--) {
    const date = addDays(iso(today), -i);
    const dow = new Date(date + "T00:00:00Z").getUTCDay();
    const weekly = [0.82, 1.04, 1.08, 1.05, 1.02, 0.97, 0.86][dow];
    const growth = 0.8 + 0.28 * ((HISTORY_DAYS - i) / HISTORY_DAYS);
    const sessions = Math.round(1850 * weekly * growth * dropped(i) * (0.88 + r() * 0.24));
    const engaged = Math.round(sessions * (0.56 + r() * 0.08));
    const tx = Math.round(sessions * (0.016 + r() * 0.004));
    const impressions = Math.round(21000 * weekly * growth * dropped(i) * (0.9 + r() * 0.2));
    const clicks = Math.round(impressions * (0.041 + r() * 0.008));
    WEB_DAILY.push({
      date, sessions, engaged, newUsers: Math.round(sessions * 0.64), totalUsers: Math.round(sessions * 0.82),
      keyEvents: Math.round(sessions * 0.034), tx, revenue: Math.round(tx * 131 * 100) / 100, views: Math.round(sessions * 3.1),
      engSec: sessions * (68 + r() * 14), clicks, impressions, posSum: impressions * (11.5 - 2.2 * ((HISTORY_DAYS - i) / HISTORY_DAYS) + r()),
    });
  }
}
const GA_CHANNELS = [["Organic Search", "google / organic", 0.34], ["Paid Search", "google / cpc", 0.27], ["Direct", "(direct) / (none)", 0.17], ["Email", "klaviyo / email", 0.09], ["Organic Social", "instagram.com / referral", 0.07], ["Referral", "outdoorgearlab.com / referral", 0.04], ["Paid Social", "facebook / paid", 0.02]];
const GA_PAGES = [["/", 0.31], ["/collections/hiking-boots", 0.16], ["/products/trailblazer-hiking-boots", 0.12], ["/collections/tents", 0.09], ["/blog/how-to-choose-a-backpacking-tent", 0.08], ["/products/ridge-down-jacket", 0.06], ["/collections/sale", 0.05], ["/products/merino-trail-socks", 0.04], ["/blog/best-hiking-trails-colorado", 0.03], ["/pages/size-guide", 0.02]];
const GSC_QUERIES = [["northwind outdoor", 0.22, 0.04, 1.2], ["waterproof hiking boots", 0.09, 0.08, 6.4], ["best backpacking tent 2 person", 0.07, 0.07, 8.1], ["merino hiking socks", 0.06, 0.05, 5.3], ["down jacket men", 0.05, 0.12, 14.6], ["lightweight hiking boots women", 0.04, 0.05, 7.9], ["how to choose a backpacking tent", 0.04, 0.06, 4.2], ["trekking poles", 0.03, 0.06, 12.3], ["packable rain jacket", 0.03, 0.07, 10.8], ["camping mug titanium", 0.02, 0.02, 6.6]];
const GSC_PAGES = [["https://northwind-outdoor.com/", 0.27, 0.06, 3.1], ["https://northwind-outdoor.com/collections/hiking-boots", 0.18, 0.15, 7.4], ["https://northwind-outdoor.com/blog/how-to-choose-a-backpacking-tent", 0.13, 0.12, 5.2], ["https://northwind-outdoor.com/products/trailblazer-hiking-boots", 0.1, 0.07, 6.9], ["https://northwind-outdoor.com/collections/tents", 0.08, 0.1, 9.3], ["https://northwind-outdoor.com/products/ridge-down-jacket", 0.06, 0.09, 13.1], ["https://northwind-outdoor.com/blog/best-hiking-trails-colorado", 0.05, 0.14, 8.8], ["https://northwind-outdoor.com/products/merino-trail-socks", 0.04, 0.05, 5.6]];

function webOut(ws) {
  const on = ((WEB_DEMO && WEB_DEMO !== "off") || state.webConnected?.[ws]) && state.workspaces[ws];
  const synced = new Date(Date.now() - 2 * 3600 * 1000).toISOString();
  const first = WEB_DAILY[0].date;
  const last = WEB_DAILY[WEB_DAILY.length - 1].date;
  const src = (product, id, name, extra) => ({
    id: `${product}-1`, product, external_id: id, name, account_name: null, currency_code: null, time_zone: null,
    login_email: "owner@northwind-outdoor.com", ...(LOST.includes("web") && state.lostSeen?.[ws] ? { status: "needs_reconnect", sync_state: "needs_reconnect" } : { status: "connected", sync_state: "up_to_date" }), last_error: null,
    history_months: 12, max_history_months: product === "analytics" ? 48 : 16, history_done: true, history_from: first,
    synced_at: synced, days: WEB_DAILY.length, first_day: first, last_day: last, ...extra,
  });
  return {
    workspace_id: ws, enabled: process.env.DEMO_WEB !== "off", configured: true, can_manage: true,
    logins: on ? [
      { id: "ga-login", product: "analytics", email: "owner@northwind-outdoor.com", status: "connected", connected_at: synced, last_error: null, can_manage: true },
      { id: "sc-login", product: "search_console", email: "owner@northwind-outdoor.com", status: "connected", connected_at: synced, last_error: null, can_manage: true },
    ] : [],
    sources: on ? [
      src("analytics", "318274551", "Northwind Outdoor – GA4", { account_name: "Northwind Outdoor", currency_code: "USD", time_zone: "America/New_York" }),
      src("search_console", "sc-domain:northwind-outdoor.com", "northwind-outdoor.com", { time_zone: "America/Los_Angeles", last_day: addDays(last, -2) }),
    ] : [],
  };
}

function websiteOut(ws, q) {
  const yesterday = addDays(iso(today), -1);
  const end = q.end ?? yesterday;
  const start = q.start ?? addDays(end, -29);
  const days = Math.round((Date.parse(end) - Date.parse(start)) / DAY) + 1;
  const ps = addDays(start, -days);
  const pe = addDays(start, -1);
  const limit = Number(q.limit ?? 10);
  const on = webOut(ws).sources.length > 0;
  const gscLast = addDays(iso(today), -3);
  const rows = (a, b, gsc = false) => WEB_DAILY.filter((d) => d.date >= a && d.date <= b && (!gsc || d.date <= gscLast));
  const sum = (list, k) => list.reduce((x, d) => x + d[k], 0);
  const r2 = (v, n = 4) => Math.round(v * 10 ** n) / 10 ** n;
  const gaTot = (list) => {
    const s = sum(list, "sessions");
    return { sessions: s, engaged_sessions: sum(list, "engaged"), engagement_rate: s ? r2(sum(list, "engaged") / s) : null, new_users: sum(list, "newUsers"), page_views: sum(list, "views"), key_events: sum(list, "keyEvents"), key_events_per_session: s ? r2(sum(list, "keyEvents") / s) : null, transactions: sum(list, "tx"), revenue: r2(sum(list, "revenue"), 2), avg_engagement_seconds_per_session: s ? r2(sum(list, "engSec") / s, 1) : null, days: list.length };
  };
  const gscTot = (list) => {
    const c = sum(list, "clicks");
    const i = sum(list, "impressions");
    return { clicks: c, impressions: i, ctr: i ? r2(c / i) : null, position: i ? r2(sum(list, "posSum") / i, 1) : null, days: list.length };
  };
  const cur = rows(start, end);
  const t = gaTot(cur);
  const g = gscTot(rows(start, end, true));
  const gaRow = (name, share, er = 0.6) => ({ name, sessions: Math.round(t.sessions * share), engaged_sessions: Math.round(t.sessions * share * er), engagement_rate: er, new_users: Math.round(t.new_users * share), key_events: Math.round(t.key_events * share), key_events_per_session: t.key_events_per_session, transactions: Math.round(t.transactions * share), revenue: r2(t.revenue * share, 2) });
  const gscRow = ([name, share, iShare, pos]) => { const c = Math.round(g.clicks * share); const i = Math.round(g.impressions * iShare); return { name, clicks: c, impressions: i, ctr: i ? r2(c / i) : null, position: pos }; };
  return {
    period: { start, end },
    previous_period: { start: ps, end: pe },
    analytics: {
      source: "Google Analytics 4 (as reported by the property)",
      connected: on,
      properties: on ? [{
        name: "Northwind Outdoor – GA4", property_id: "318274551", account_name: "Northwind Outdoor", currency: "USD", time_zone: "America/New_York", status: "connected", history_complete: true, imported_from: WEB_DAILY[0].date, last_synced_at: new Date().toISOString(),
        totals: t, previous: gaTot(rows(ps, pe)),
        channels: GA_CHANNELS.map(([ch, , sh], i) => gaRow(ch, sh, [0.63, 0.58, 0.55, 0.66, 0.41, 0.6, 0.38][i])),
        sources: GA_CHANNELS.slice(0, limit).map(([, sm, sh]) => gaRow(sm, sh)),
        landing_pages: GA_PAGES.slice(0, limit).map(([pg, sh], i) => gaRow(pg, sh, [0.52, 0.64, 0.71, 0.6, 0.77, 0.66, 0.49, 0.58, 0.81, 0.69][i])),
        daily: cur.map((d) => ({ day: d.date, sessions: d.sessions, engaged_sessions: d.engaged, total_users: d.totalUsers, new_users: d.newUsers, key_events: d.keyEvents, transactions: d.tx, revenue: d.revenue, engagement_rate: r2(d.engaged / d.sessions) })),
      }] : [],
    },
    search: {
      source: "Google Search Console (Google web search results)",
      connected: on,
      sites: on ? [{
        name: "northwind-outdoor.com", site_url: "sc-domain:northwind-outdoor.com", status: "connected", history_complete: true, imported_from: WEB_DAILY[0].date, last_synced_at: new Date().toISOString(), latest_day_with_data: gscLast,
        totals: g, previous: gscTot(rows(ps, end > gscLast && start <= gscLast ? addDays(gscLast, -days) : pe, true)),
        queries: GSC_QUERIES.slice(0, limit).map(gscRow), pages: GSC_PAGES.slice(0, limit).map(gscRow),
        daily: rows(start, end, true).map((d) => ({ day: d.date, clicks: d.clicks, impressions: d.impressions, ctr: r2(d.clicks / d.impressions), position: r2(d.posSum / d.impressions, 1) })),
      }] : [],
    },
    warnings: on && end > gscLast ? [`northwind-outdoor.com: Search Console has data up to ${gscLast} (it is usually 2-3 days behind); later days are missing, not zero.`] : [],
  };
}

// ---------- Shopify (DEMO_SHOPIFY=1 | importing) ----------

const SHOP_PRODUCTS = [
  // title, price, unit cost (null = no cost per item in Shopify), popularity
  ["Trailblazer Hiking Boots", 149, 62, 9],
  ["Summit 2-Person Tent", 289, 131, 5],
  ["Ridge Down Jacket", 219, 88, 6],
  ["Merino Trail Socks (3 pack)", 32, 9, 14],
  ["Alpine 45L Backpack", 179, 74, 5],
  ["Basecamp Sleeping Bag", 159, 66, 4],
  ["Titanium Camp Mug", 29, 8, 8],
  ["Trekking Poles (pair)", 89, null, 4],
  ["Headlamp 400", 45, 14, 7],
  ["Packable Rain Shell", 129, 51, 5],
];
if (process.env.DEMO_COSTS === "missing") for (const i of [0, 1, 2, 4]) SHOP_PRODUCTS[i][2] = null;
const SHOP_DAILY = []; // { date, orders, gross, discounts, refunds, newC, retC, lines: {i: [units, net]} }
{
  let sd = 11;
  const r = () => ((sd = (sd * 16807) % 2147483647) - 1) / 2147483646;
  const weights = SHOP_PRODUCTS.reduce((a, p) => a + p[3], 0);
  for (let i = HISTORY_DAYS; i >= 1; i--) {
    const date = addDays(iso(today), -i);
    const dow = new Date(date + "T00:00:00Z").getUTCDay();
    const weekly = [0.9, 1.0, 1.04, 1.02, 1.0, 1.08, 0.96][dow];
    const growth = 0.75 + 0.3 * ((HISTORY_DAYS - i) / HISTORY_DAYS);
    const orders = Math.round(34 * weekly * growth * dropped(i) * (0.8 + r() * 0.4));
    const lines = {};
    let gross = 0;
    for (let o = 0; o < orders; o++) {
      const items = 1 + Math.floor(r() * 2.2);
      for (let k = 0; k < items; k++) {
        let pick = r() * weights;
        let idx = 0;
        while (pick > SHOP_PRODUCTS[idx][3]) pick -= SHOP_PRODUCTS[idx++][3];
        const price = SHOP_PRODUCTS[idx][1];
        lines[idx] ??= [0, 0];
        lines[idx][0] += 1;
        lines[idx][1] += price * 0.93;
        gross += price;
      }
    }
    const discounts = Math.round(gross * 0.07 * 100) / 100;
    const refunds = Math.round(gross * (0.02 + r() * 0.04) * 100) / 100;
    const newC = Math.round(orders * (0.58 + r() * 0.1));
    SHOP_DAILY.push({ date, orders, gross: Math.round(gross * 100) / 100, discounts, refunds, newC, retC: orders - newC, lines });
  }
}
const SHOPIFY_DEMO = process.env.DEMO_SHOPIFY ?? "";

function shopifyOut(ws) {
  const stores = [];
  if ((SHOPIFY_DEMO || state.shopConnected?.[ws]) && state.workspaces[ws]) {
    const importing = SHOPIFY_DEMO === "importing" || (!SHOPIFY_DEMO && !!state.shopConnected?.[ws]);
    stores.push({
      id: "store1",
      shop_domain: "northwind-outdoor.myshopify.com",
      name: "Northwind Outdoor",
      currency_code: "USD",
      time_zone: "America/New_York",
      status: "connected",
      sync_state: importing ? "importing_history" : "up_to_date",
      last_error: null,
      connected_at: addDays(iso(today), -12) + "T10:02:00Z",
      history_months: 12,
      history_done: !importing,
      history_from: addDays(iso(today), -365),
      orders_synced_at: new Date(Date.now() - 11 * 60e3).toISOString(),
      products_synced_at: new Date(Date.now() - 5 * 3600e3).toISOString(),
      orders: importing ? 1840 : SHOP_DAILY.slice(-365).reduce((a, d) => a + d.orders, 0),
      excluded_orders: importing ? 0 : state.shopifyTestOrders ? 1 : 3,
      test_orders: importing ? 0 : 2,
      include_test_orders: !!state.shopifyTestOrders,
      first_order: importing ? addDays(iso(today), -60) : addDays(iso(today), -365),
      last_order: addDays(iso(today), -1),
      products: SHOP_PRODUCTS.length,
      variants: 46,
      variants_with_cost: 43,
      customers_count: 9214,
    });
  }
  if (LOST.includes("shopify") && stores.length) stores.push({ ...stores[0], id: "store2", shop_domain: "northwind-outlet.myshopify.com", name: "Northwind Outlet", status: "needs_reconnect", sync_state: "needs_reconnect", orders_synced_at: addDays(iso(today), -9) + "T10:00:00Z" });
  return { workspace_id: ws, configured: true, missing_settings: [], can_manage: true, can_delete_data: true, max_history_months: 48, stores };
}

function storeTotals(start, end) {
  const days = SHOP_DAILY.filter((d) => d.date >= start && d.date <= end);
  const t = { orders: 0, gross_sales: 0, discounts: 0, refunds: 0, new_customers: 0, returning_customers: 0 };
  const lines = {};
  for (const d of days) {
    t.orders += d.orders;
    t.gross_sales += d.gross;
    t.discounts += d.discounts;
    t.refunds += d.refunds;
    t.new_customers += d.newC;
    t.returning_customers += d.retC;
    for (const [i, [u, n]] of Object.entries(d.lines)) {
      lines[i] ??= [0, 0];
      lines[i][0] += u;
      lines[i][1] += n;
    }
  }
  const r2 = (v) => Math.round(v * 100) / 100;
  let cost = 0;
  let costedNet = 0;
  let net = 0;
  for (const [i, [u, n]] of Object.entries(lines)) {
    net += n;
    if (SHOP_PRODUCTS[i][2] != null) {
      cost += u * SHOP_PRODUCTS[i][2];
      costedNet += n;
    }
  }
  const retCustomers = Math.round(t.returning_customers * 0.8);
  return {
    totals: {
      orders: t.orders,
      gross_sales: r2(t.gross_sales),
      discounts: r2(t.discounts),
      refunds: r2(t.refunds),
      net_sales: r2(t.gross_sales - t.discounts - t.refunds),
      shipping: r2(t.orders * 6.4),
      tax: r2((t.gross_sales - t.discounts) * 0.07),
      average_order_value: t.orders ? r2((t.gross_sales - t.discounts) / t.orders) : null,
      units: Object.values(lines).reduce((a, [u]) => a + u, 0),
      customers: t.new_customers + retCustomers,
      new_customers: t.new_customers,
      returning_customers: retCustomers,
      returning_order_share: t.orders ? Math.round((t.returning_customers / t.orders) * 10000) / 10000 : null,
      product_cost: r2(cost),
      cost_coverage: net ? Math.round((costedNet / net) * 10000) / 10000 : null,
    },
    lines,
  };
}

function spendBetween(ws, start, end) {
  return Math.round(scope(ws, { start, end }).rows(start, end).reduce((a, f) => a + f.cost, 0) * 100) / 100;
}

// Costs the owner entered (same shape as GET /api/workspaces/{id}/costs).
const costsState = {};
if (process.env.DEMO_COSTS === "1")
  costsState.ws1 = [
    { currency: "USD", kind: "payment_fee", start_date: null, amount: 0.3, percent: 2.9 },
    { currency: "USD", kind: "shipping", start_date: null, amount: 7.5, percent: null },
    { currency: "USD", kind: "shipping", start_date: addDays(iso(today), -20), amount: 8, percent: null },
    { currency: "USD", kind: "fixed_monthly", start_date: null, amount: 6200, percent: null },
  ];
const costsOut = (ws) => ({ items: costsState[ws] ?? [], store_currencies: shopifyOut(ws).stores.length ? ["USD"] : [], can_edit: CAPS.manage.includes(DEMO_ROLE) });

// The real calculation (python -m getmatics.metrics.profit) on the demo figures.
const profitCache = new Map();
function profitOf(ws, periods) {
  const input = JSON.stringify(
    periods.map(({ start, end, totals, spend }) => ({
      start, end, net_sales: totals.net_sales, ad_spend: spend, costs: costsState[ws] ?? [],
      days: SHOP_DAILY.filter((d) => d.date >= start && d.date <= end).map((d) => {
        const lines = Object.entries(d.lines).map(([i, [units, net]]) => ({ units, net, cost: SHOP_PRODUCTS[i][2] }));
        const add = (rows, f) => Math.round(rows.reduce((a, l) => a + f(l), 0) * 100) / 100;
        const costed = lines.filter((l) => l.cost != null);
        return {
          date: d.date, orders: d.orders, products: Math.round((d.gross - d.discounts) * 100) / 100, shipping: Math.round(d.orders * 640) / 100,
          line_net: add(lines, (l) => l.net), costed_net: add(costed, (l) => l.net), known_cost: add(costed, (l) => l.units * l.cost),
          uncosted_units: add(lines.filter((l) => l.cost == null), (l) => l.units),
        };
      }),
    })),
  );
  if (!profitCache.has(input)) {
    const p = spawnSync("uv", ["run", "--quiet", "python", "-m", "getmatics.metrics.profit"], { cwd: BACKEND, input, encoding: "utf8" });
    if (p.status !== 0) throw new Error(p.stderr);
    profitCache.set(input, JSON.parse(p.stdout));
  }
  return profitCache.get(input);
}

function blendedOf(t, spend, profit, margin) {
  const r2 = (v) => (v == null ? null : Math.round(v * 100) / 100);
  return {
    ad_spend: spend || null,
    total_roas: spend ? r2(t.net_sales / spend) : null,
    cost_per_new_customer: spend && t.new_customers ? r2(spend / t.new_customers) : null,
    ad_spend_share_of_sales: spend && t.net_sales ? Math.round((spend / t.net_sales) * 10000) / 10000 : null,
    estimated_profit: profit,
    estimated_margin: margin,
  };
}

function topProducts(lines, limit, sort = "net_sales") {
  const r2 = (v) => Math.round(v * 100) / 100;
  const rows = Object.entries(lines).map(([i, [u, n]]) => {
    const [title, , unitCost] = SHOP_PRODUCTS[i];
    const cost = unitCost == null ? null : u * unitCost;
    const profit = cost == null ? null : n - cost;
    return { product: title, units: u, orders: Math.round(u * 0.9), net_sales: r2(n), product_cost: cost == null ? null : r2(cost), gross_profit: profit == null ? null : r2(profit), margin: profit == null ? null : Math.round((profit / n) * 10000) / 10000, cost_known: cost != null };
  });
  const key = sort === "units" ? "units" : sort === "profit" ? "gross_profit" : "net_sales";
  return rows.sort((a, b) => (b[key] ?? -1e12) - (a[key] ?? -1e12)).slice(0, limit);
}

function salesOut(ws, q) {
  const yesterday = addDays(iso(today), -1);
  const end = q.end ?? yesterday;
  const start = q.start ?? addDays(end, -29);
  const days = Math.round((Date.parse(end) - Date.parse(start)) / DAY) + 1;
  const back = (d) => `${Number(d.slice(0, 4)) - 1}${d.slice(4)}`;
  const ps = q.compare === "year" ? back(start) : addDays(start, -days);
  const pe = q.compare === "year" ? back(end) : addDays(start, -1);
  const store = shopifyOut(ws).stores[0];
  const base = { period: { start, end }, previous_period: { start: ps, end: pe }, source: "Shopify (orders, refunds and product costs as recorded in the store)", connected: !!store, stores: [], currencies: [], warnings: [] };
  if (!store) return { ...base, warnings: ["No Shopify store is connected to this workspace."] };
  base.stores = [{ name: store.name, shop_domain: store.shop_domain, currency: "USD", status: "connected", history_complete: store.history_done, last_synced_at: store.orders_synced_at, customers_count: store.customers_count }];
  if (!store.history_done) base.warnings.push("The store's order history is still importing; figures may be incomplete.");
  const cur = storeTotals(start, end);
  const prev = storeTotals(ps, pe);
  const spend = spendBetween(ws, start, end);
  const prevSpend = spendBetween(ws, ps, pe);
  const daily = [];
  for (let d = start; d <= end; d = addDays(d, 1)) {
    const x = SHOP_DAILY.find((r) => r.date === d);
    daily.push({ date: d, orders: x?.orders ?? 0, net_sales: x ? Math.round((x.gross - x.discounts - x.refunds) * 100) / 100 : 0, refunds: x?.refunds ?? 0, ad_spend: spendBetween(ws, d, d) });
  }
  const channels = [
    ["google / cpc", 0.38],
    ["direct", 0.21],
    ["google", 0.14],
    ["klaviyo / email", 0.11],
    ["instagram", 0.08],
    ["facebook / paid", 0.05],
    ["pos", 0.03],
  ].map(([source, share]) => ({ source, orders: Math.round(cur.totals.orders * share), sales: Math.round(cur.totals.gross_sales * 0.93 * share * 100) / 100 }));
  const { periods: [profit, before], not_comparable } = profitOf(ws, [
    { start, end, totals: cur.totals, spend },
    { start: ps, end: pe, totals: prev.totals, spend: prevSpend },
  ]);
  const earlier = not_comparable ? {} : before;
  const uncosted = topProducts(cur.lines, 50).filter((p) => !p.cost_known).slice(0, 5);
  base.currencies.push({
    currency: "USD",
    totals: cur.totals,
    previous: prev.totals,
    blended: blendedOf(cur.totals, spend, profit.estimated_profit, profit.margin),
    previous_blended: blendedOf(prev.totals, prevSpend, earlier.estimated_profit ?? null, earlier.margin ?? null),
    profit: {
      ...profit, not_comparable,
      previous_estimated_profit: earlier.estimated_profit ?? null, previous_profit_from_orders: earlier.profit_from_orders ?? null,
      products_without_cost: uncosted.map((p) => ({ product: p.product, net_sales: p.net_sales })),
    },
    top_products: topProducts(cur.lines, Number(q.products ?? 10)),
    channels,
    daily,
  });
  return base;
}

function storeInsightInputs(ws, q, s) {
  if (!shopifyOut(ws).stores.length) return null;
  const sales = salesOut(ws, q);
  const cur = sales.currencies[0];
  const yesterday = addDays(iso(today), -1);
  const monthStart = yesterday.slice(0, 8) + "01";
  const lmEnd = addDays(monthStart, -1);
  const lmStart = lmEnd.slice(0, 8) + "01";
  const backMonth = (d) => { const p = addDays(d.slice(0, 8) + "01", -1); return p.slice(0, 8) + String(Math.min(Number(d.slice(8)), Number(p.slice(8)))).padStart(2, "0"); };
  const block = (start, end, ps, pe) => ({ start, end, previous_start: ps, previous_end: pe, totals: storeTotals(start, end).totals, previous: storeTotals(ps, pe).totals });
  const lines = storeTotals(sales.period.start, sales.period.end).lines;
  return {
    currency: "USD",
    costs_known: cur.profit.status === "ok",
    period: { totals: cur.totals, previous: cur.previous, blended: cur.blended, previous_blended: cur.previous_blended, profit: cur.profit, daily: cur.daily, top_products: cur.top_products, profitable_products: topProducts(lines, 10, "profit") },
    last_month: block(lmStart, lmEnd, addDays(lmStart, -1).slice(0, 8) + "01", addDays(lmStart, -1)),
    month_to_date: block(monthStart, yesterday, backMonth(monthStart), backMonth(yesterday)),
    last_7_days: block(addDays(yesterday, -6), yesterday, addDays(yesterday, -13), addDays(yesterday, -7)),
    warnings: sales.warnings,
  };
}

function webInsightInputs(ws, period, prev) {
  const w = websiteOut(ws, { ...period, limit: 8 });
  const p = w.analytics.properties[0];
  const g = w.search.sites[0];
  if (!p) return null;
  const prevTotals = websiteOut(ws, { ...prev, limit: 8 }).analytics.properties[0].channels;
  return {
    properties: 1, sites: 1, not_explained: null,
    ga: { name: p.name, currency: p.currency, totals: p.totals, previous: p.previous, landing_pages: p.landing_pages, not_comparable: null, channels: p.channels.map((c, i) => ({ name: c.name, sessions: c.sessions, previous_sessions: prevTotals[i].sessions, transactions: c.transactions, revenue: c.revenue })) },
    gsc: { name: g.name, start: period.start, end: g.latest_day_with_data < period.end ? g.latest_day_with_data : period.end, totals: g.totals, previous: g.previous, queries: g.queries, not_comparable: null },
  };
}

function insightInputs(ws, q) {
  const sc = scope(ws, q);
  const s = summary(sc);
  const base = { currency: "USD", period: s.period, previous_period: s.previous_period, totals: s.totals, accounts: sc.accounts.length, mixed_currency: false, last_activity: s.last_activity, connected: [...new Set(sc.accounts.map((a) => a.platform))], ad_platforms: q.platform ? [q.platform] : [...new Set(sc.accounts.map((a) => a.platform))].sort(), platform: q.platform ?? null, today: iso(today), targets: { ...targetsForInsights(ws, "USD"), ...(q.platform ? { monthly_budget: null } : {}) }, sync: { failed_reports: [], connection: "connected" } };
  const store = storeInsightInputs(ws, q, s);
  if (store) {
    base.store = store;
    base.connected = [...base.connected, "shopify", ...(store.costs_known ? ["product_costs"] : [])];
  }
  const site = webInsightInputs(ws, s.period, s.previous_period);
  if (site) {
    base.website = site;
    base.website_open = true;
    base.connected = [...base.connected, "google_analytics", "search_console"];
  }
  if (!s.totals) return base;
  const at = (start, end) => scope(ws, { ...q, start, end });
  const all = { limit: "200" };
  const yesterday = addDays(iso(today), -1);
  const cal = (start, end, ps, pe) => ({ start, end, previous_start: ps, previous_end: pe, totals: compareTotals(ws, q, start, end, ps, pe) });
  const monthStart = yesterday.slice(0, 8) + "01";
  const lmEnd = addDays(monthStart, -1);
  const lmStart = lmEnd.slice(0, 8) + "01";
  const backMonth = (d) => { const p = addDays(d.slice(0, 8) + "01", -1); return p.slice(0, 8) + String(Math.min(Number(d.slice(8)), Number(p.slice(8)))).padStart(2, "0"); };
  return {
    ...base,
    campaigns: rank(sc, "campaigns", all).results,
    campaigns_prev: rank(at(s.previous_period.start, s.previous_period.end), "campaigns", all).results,
    keywords: rank(sc, "keywords", all).results,
    search_terms: rank(sc, "search_terms", all).results,
    products: rank(sc, "products", all).results,
    devices: breakdown(sc, "device").results,
    countries: breakdown(sc, "country").results,
    weekdays: breakdown(sc, "day_of_week").results,
    hours: breakdown(sc, "hour").results,
    calendar: {
      last_month: cal(lmStart, lmEnd, addDays(lmStart, -1).slice(0, 8) + "01", addDays(lmStart, -1)),
      last_7_days: cal(addDays(yesterday, -6), yesterday, addDays(yesterday, -13), addDays(yesterday, -7)),
      month_to_date: cal(monthStart, yesterday, backMonth(monthStart), backMonth(yesterday)),
    },
  };
}

function compareTotals(ws, q, start, end, ps, pe) {
  const cur = derive(sum(scope(ws, { ...q, start, end }).rows(start, end)));
  const prevRows = scope(ws, { ...q, start: ps, end: pe }).rows(ps, pe);
  const prev = derive(sum(prevRows));
  return Object.fromEntries(KEYS.map((k) => [k, change(cur[k], prevRows.length ? prev[k] : null)]));
}

// ---------- monthly client report ----------

const DEMO_LOGO =
  "data:image/svg+xml;utf8," +
  encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="260" height="60"><circle cx="30" cy="30" r="22" fill="#0e7c66"/><circle cx="30" cy="30" r="9" fill="#ffd166"/><text x="66" y="38" font-family="Georgia,serif" font-size="24" font-weight="700" fill="#1b2430">Bright Ads Studio</text></svg>');
const brandingState = process.env.DEMO_BRAND ? { name: "Bright Ads Studio", logo: DEMO_LOGO, color: "#0e7c66", contact: "hello@brightads.example · brightads.example", is_set: true } : { name: null, logo: null, color: null, contact: null, is_set: false };
const reportNotes = {};

async function clientReport(ws, month) {
  const yesterday = addDays(iso(today), -1);
  const start = `${month}-01`;
  const last = addDays(addDays(start, 31).slice(0, 8) + "01", -1);
  const complete = last <= yesterday;
  const end = complete ? last : yesterday;
  const pLast = addDays(start, -1);
  const pStart = pLast.slice(0, 8) + "01";
  const days = Math.round((Date.parse(end) - Date.parse(start)) / DAY);
  const pEnd = complete || addDays(pStart, days) > pLast ? pLast : addDays(pStart, days);
  const fig = (a, b) => ({ value: a ?? null, previous: b ?? null, change_pct: a != null && b ? Math.round(((a - b) / Math.abs(b)) * 1000) / 10 : null });
  const figs = (a, b, keys) => Object.fromEntries(keys.map((k) => [k, fig(a[k], b?.[k])]));
  const names = { google_ads: "Google Ads", meta_ads: "Meta Ads" };

  const cur = salesOut(ws, { start, end, products: "5" }).currencies[0];
  const prev = salesOut(ws, { start: pStart, end: pEnd }).currencies[0];
  const sales = cur
    ? [{
        currency: "USD",
        figures: { ...figs(cur.totals, prev.totals, ["net_sales", "orders", "average_order_value", "new_customers", "returning_customers", "refunds"]), ...figs(cur.blended, prev.blended, ["ad_spend", "total_roas", "cost_per_new_customer"]) },
        daily: cur.daily,
        products: cur.top_products.map((p) => ({ name: p.product, units: p.units, orders: p.orders, net_sales: p.net_sales })),
      }]
    : [];

  const all = ["cost", "impressions", "clicks", "ctr", "avg_cpc", "conversions", "conversion_rate", "cost_per_conversion", "conversions_value", "roas"];
  const totals = (platform, keys) => {
    const at = (a, b) => derive(sum(scope(ws, { start: a, end: b, platform }).rows(a, b)));
    return figs(at(start, end), at(pStart, pEnd), keys);
  };
  const sc = scope(ws, { start, end });
  const platforms = [...new Set(sc.accounts.map((a) => a.platform ?? "google_ads"))];
  const rows = sc.rows(start, end);
  const byDay = {};
  for (const f of rows) {
    const d = (byDay[f.date] ??= { date: f.date, cost: 0, clicks: 0, conversions: 0 });
    for (const k of ["cost", "clicks", "conversions"]) d[k] += f[k];
  }
  const ranked = rank(sc, "campaigns", { limit: "5" });
  const ads = rows.length
    ? {
        currency: "USD",
        totals: totals(undefined, platforms.length === 1 ? all : ["cost", "impressions", "clicks", "ctr", "avg_cpc"]),
        platforms: platforms.map((p) => ({ platform: p, name: names[p], currency: "USD", figures: totals(p, all) })),
        daily: Object.values(byDay),
        campaigns: ranked.results.map((c) => ({ name: c.campaign, platform: names[c.platform ?? "google_ads"], currency: "USD", cost: c.cost, conversions: c.conversions, cost_per_conversion: c.cost_per_conversion, conversions_value: c.conversions_value, roas: c.roas })),
        campaign_count: ranked.total_rows,
      }
    : null;

  const web = websiteOut(ws, { start, end, limit: "5" });
  const webPrev = websiteOut(ws, { start: pStart, end: pEnd, limit: "1" });
  const website = web.analytics.properties.length
    ? {
        analytics: web.analytics.properties.map((g) => ({ name: g.name, figures: figs(g.totals, webPrev.analytics.properties[0].totals, ["sessions", "new_users", "engagement_rate", "key_events"]), channels: g.channels.slice(0, 5).map((c) => ({ name: c.name, sessions: c.sessions })) })),
        search: web.search.sites.map((g) => ({ name: g.name, figures: figs(g.totals, webPrev.search.sites[0].totals, ["clicks", "impressions", "ctr", "position"]), queries: g.queries.map((x) => ({ name: x.name, clicks: x.clicks, position: x.position })) })),
      }
    : null;

  const against = new Date(pStart + "T00:00:00Z").toLocaleDateString("en-US", { month: "long", timeZone: "UTC" });
  const highlights = await runInsights({ report: { sales, ads, website }, against: complete ? against : `the same days of ${against}` }, "getmatics.metrics.client_report");
  const checks = [...(complete ? [] : ["This month is still running. The report covers it up to yesterday."]), ...(end >= addDays(iso(today), -13) ? ["Conversions from the last 14 days may still go up as Google records late conversions."] : [])];
  return {
    workspace: { id: ws, name: state.workspaces[ws].name, organization_id: orgOf(ws).id },
    month, period: { start, end }, previous_period: { start: pStart, end: pEnd }, complete,
    branding: { ...brandingState, default_name: orgOf(ws).name },
    notes: reportNotes[`${ws}|${month}`] ?? { summary: null, next_steps: null, updated_at: null },
    can_edit: CAPS.manage.includes(DEMO_ROLE), can_brand: DEMO_ROLE === "owner" || DEMO_ROLE === "admin",
    sales, ads, website, highlights, checks,
  };
}

function runInsights(inputs, module = "getmatics.metrics.insights") {
  return new Promise((resolve, reject) => {
    const p = spawn("uv", ["run", "--quiet", "python", "-m", module], { cwd: BACKEND });
    let out = "";
    let err = "";
    p.stdout.on("data", (d) => (out += d));
    p.stderr.on("data", (d) => (err += d));
    p.on("error", reject);
    p.on("close", (code) => (code === 0 ? resolve(JSON.parse(out)) : reject(new Error(err || `exit ${code}`))));
    p.stdin.end(JSON.stringify(inputs));
  });
}

// Fix this week: the real rules (python -m getmatics.metrics.fixes) on the demo figures.
// DEMO_FIXES=1 starts with four fixes already done, one per kind of result.
const fixActs = {};
function fixInputs(ws, q) {
  const yesterday = addDays(iso(today), -1);
  const iq = { ...q, start: addDays(yesterday, -27), end: yesterday };
  const sc = scope(ws, iq);
  const base = insightInputs(ws, iq);
  if (!base.totals) return base;
  const zero = (level, id) => rank(sc, level, { limit: "200" }).results.filter((r) => r.conversions === 0 && r.cost > 0 && (r.status ?? "ENABLED") === "ENABLED").map((r) => ({ ...r, ...id(r) }));
  const group = (r) => ({ ad_group_ids: [r.campaign_id * 10 + (r.ad_group.endsWith("Broad") ? 1 : 0)] });
  const products = new Map();
  for (const r of zero("products", () => ({})).filter((r) => r.campaign_id !== 104)) {
    const k = `${r.account}|${r.product_title}`;
    const p = products.get(k) ?? { account: r.account, product_item_id: r.product_title, product_title: r.product_title, cost: 0, clicks: 0 };
    products.set(k, { ...p, cost: p.cost + r.cost, clicks: p.clicks + r.clicks });
  }
  return {
    ...base,
    account_platforms: Object.fromEntries(sc.accounts.map((a) => [a.customer_id, a.platform])),
    account_names: Object.fromEntries(sc.accounts.map((a) => [a.customer_id, a.name])),
    account_daily: [],
    zero_terms: zero("search_terms", group),
    zero_keywords: zero("keywords", (r) => ({ ad_group_id: group(r).ad_group_ids[0] })),
    zero_products: [...products.values()],
  };
}
const demoFix = (days, kind, title, amount, bar, before, after) => ({
  id: `demo-${kind}`, status: "done", acted_on: addDays(iso(today), -days), measured: [before && { days: 28, conversions: 0, value: 0, ...before }, after && { conversions: 0, value: 0, ...after }],
  snapshot: { kind, title, amount, amount_note: "", currency: "USD", bar, tokens: [`demo-${kind}`] },
});
if (process.env.DEMO_FIXES === "1")
  fixActs.ws1 = [
    demoFix(5, "keywords", "Pause the keyword “trail shoes”", 240, {}, { cost: 240 }, { days: 4, cost: 0 }),
    demoFix(15, "search_terms", "Block the search “free hiking maps”", 212, {}, { cost: 212 }, { days: 14, cost: 3 }),
    demoFix(29, "campaign_low", "Rein in “Shopping – Tents”", 1140, { efficiency: 1.6, value: true }, { cost: 4200, conversions: 60, value: 5040 }, { days: 28, cost: 3900, conversions: 66, value: 5850 }),
    demoFix(23, "products", "Check price and stock on Camp Mug", 131, {}, { cost: 131 }, { days: 22, cost: 99 }),
  ];
const fixesOut = async (ws, q) => {
  const acts = fixActs[ws] ?? [];
  const out = await runInsights({ inputs: fixInputs(ws, q), acts, measured: Object.fromEntries(acts.map((a) => [a.id, a.measured])) }, "getmatics.metrics.fixes");
  return { ...out, can_edit: CAPS.manage.includes(DEMO_ROLE) };
};

// AI connections (one ChatGPT connection, used an hour ago).
let aiConnections = [
  {
    id: "c1",
    app_name: "ChatGPT",
    client_host: "chatgpt.com",
    scopes: ["analytics.read"],
    created_at: new Date(Date.now() - 3 * 86400e3).toISOString(),
    last_used_at: new Date(Date.now() - 3600e3).toISOString(),
  },
];

// ---------- routes ----------

function json(res, body, status = 200) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}
function redirect(res, to) {
  res.writeHead(302, { Location: to });
  res.end();
}
async function body(req) {
  let data = "";
  for await (const chunk of req) data += chunk;
  return data ? JSON.parse(data) : {};
}

async function api(req, res, url) {
  const p = url.pathname;
  const q = Object.fromEntries(url.searchParams);
  let m;
  if (p === "/api/me") {
    return json(res, { ...user, organizations: state.orgs.map((o) => ({ ...o, workspaces: o.workspaces.filter((w) => !state.workspaces[w].archived_at).map(wsOut) })) });
  }
  if (p === "/api/organizations" && req.method === "POST") {
    const b = await body(req);
    const org = createOrg(b.name, b);
    return json(res, { ...org, workspaces: org.workspaces.map(wsOut) }, 201);
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/workspaces$/))) {
    const { name, profile } = await body(req);
    return json(res, wsOut(createWs(state.orgs.find((o) => o.id === m[1]), name, profile).id), 201);
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)$/)) && req.method === "PATCH") {
    const org = state.orgs.find((o) => o.id === m[1]);
    const b = await body(req);
    if (b.name) org.name = b.name;
    if (b.account_type) org.account_type = b.account_type;
    if (b.onboarding_complete) org.onboarding_complete = true;
    return json(res, { ...org, workspaces: org.workspaces.map(wsOut) });
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/report-branding$/))) {
    if (req.method === "PUT") Object.assign(brandingState, await body(req), { is_set: true });
    return json(res, { ...brandingState, default_name: state.orgs.find((o) => o.id === m[1]).name });
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/overview$/))) {
    const org = state.orgs.find((o) => o.id === m[1]);
    const rows = org.workspaces.filter((w) => !state.workspaces[w].archived_at).map(clientRow);
    const by = {};
    for (const r of rows) if (r.currency && r.spend !== null) (by[r.currency] ??= { currency: r.currency, spend: 0, clients: 0 }), (by[r.currency].spend += r.spend), by[r.currency].clients++;
    return json(res, { organization: { id: org.id, name: org.name, account_type: org.account_type, can_manage: DEMO_ROLE === "owner" || DEMO_ROLE === "admin" }, clients: rows, spend_by_currency: Object.values(by).sort((a, b) => b.spend - a.spend) });
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/archived-workspaces$/))) {
    const org = state.orgs.find((o) => o.id === m[1]);
    return json(res, org.workspaces.filter((w) => state.workspaces[w].archived_at).map(wsOut));
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/team$/))) {
    return json(res, { ...team, invitations: team.invitations.map((i) => invOut(i)), can_invite: true, can_manage_admins: true });
  }
  if ((m = p.match(/^\/api\/organizations\/([^/]+)\/invitations$/))) {
    const { email } = await body(req);
    const inv = { id: `inv${team.invitations.length + 1}`, email, role: "admin", workspace_id: null, workspace_name: null, status: "pending", created_at: new Date().toISOString(), expires_at: addDays(iso(today), 14) + "T00:00:00Z", emailed: true };
    team.invitations.unshift(inv);
    return json(res, invOut(inv, true), 201);
  }
  if (p === "/api/invitations/pending") return json(res, process.env.DEMO_INVITE ? [{ id: "pi1", organization_name: "Bright Ads Studio", workspace_name: "Northwind Outdoor", role: "client_viewer", invited_by: "maya@brightads.example", expires_at: addDays(iso(today), 12) + "T00:00:00Z" }] : []);
  if (p === "/api/invitations/accept") return json(res, { organization_id: "org1", workspace_id: "ws1" });
  if ((m = p.match(/^\/api\/invitations\/([^/]+)\/(resend|revoke)$/))) {
    const inv = team.invitations.find((i) => i.id === m[1]);
    if (m[2] === "revoke") {
      team.invitations = team.invitations.filter((i) => i.id !== m[1]);
      res.writeHead(204);
      return res.end();
    }
    return json(res, invOut(inv, true));
  }
  if ((m = p.match(/^\/api\/ai-connections\/([^/]+)$/)) && req.method === "DELETE") {
    aiConnections = aiConnections.filter((c) => c.id !== m[1]);
    res.writeHead(204);
    return res.end();
  }
  if (!(m = p.match(/^\/api\/workspaces\/([^/]+)(\/.*)?$/)) || !state.workspaces[m[1]]) return json(res, { detail: "Not found" }, 404);
  const ws = m[1];
  const rest = m[2] ?? "";
  if (rest === "" && req.method === "PATCH") {
    Object.assign(state.workspaces[ws], await body(req));
    return json(res, wsOut(ws));
  }
  if (rest === "") return json(res, wsOut(ws));
  if (rest === "/archive" || rest === "/restore") {
    state.workspaces[ws].archived_at = rest === "/archive" ? new Date().toISOString() : null;
    return json(res, wsOut(ws));
  }
  if (rest === "/team") {
    const role = DEMO_ROLE;
    if (!CAPS.view_team.includes(role)) return json(res, { detail: "Your role cannot see the team" }, 403);
    const can = CAPS.invite.includes(role);
    return json(res, { members: team.members, invitations: can ? team.invitations.filter((i) => i.workspace_id).map((i) => invOut(i)) : [], can_invite: can, can_manage_admins: role === "owner" || role === "admin" });
  }
  if (rest === "/invitations") {
    const { email, role } = await body(req);
    const inv = { id: `inv${team.invitations.length + 1}`, email, role, workspace_id: ws, workspace_name: state.workspaces[ws].name, status: "pending", created_at: new Date().toISOString(), expires_at: addDays(iso(today), 14) + "T00:00:00Z", emailed: true };
    team.invitations.unshift(inv);
    return json(res, invOut(inv, true), 201);
  }
  if ((m = rest.match(/^\/members\/([^/]+)$/))) {
    const mem = team.members.find((x) => x.user_id === m[1]);
    if (req.method === "DELETE") {
      team.members = team.members.filter((x) => x.user_id !== m[1]);
      res.writeHead(204);
      return res.end();
    }
    mem.role = (await body(req)).role;
    return json(res, mem);
  }
  if (rest === "/ai-connections") {
    return json(res, { mcp_url: "http://localhost:8001/mcp", connections: aiConnections });
  }
  if (rest.startsWith("/google-ads/logins/") && req.method === "DELETE") {
    for (const w of orgOf(ws).workspaces) {
      state.conns[w].status = "disconnected";
      for (const a of state.conns[w].accounts) a.selected = false;
    }
    return json(res, connOut(ws));
  }
  const del = rest.match(/^\/google-ads\/accounts\/([^/]+)\/delete-data$/);
  if (del) {
    const a = state.conns[ws].accounts.find((x) => x.customer_id === del[1]);
    if (a) a.selected = false;
    return json(res, connOut(ws));
  }
  const keep = rest.match(/^\/google-ads\/accounts\/([^/]+)\/keep-here$/);
  if (keep) {
    for (const w of siblings(ws)) for (const a of state.conns[w].accounts) if (a.customer_id === keep[1]) a.selected = false;
    return json(res, connOut(ws));
  }
  if (rest === "/billing" || rest === "/billing/refresh") return json(res, billingOut(ws));
  if (rest === "/billing/checkout") {
    // Stripe's own page is skipped: straight back as if the test card had been paid.
    bought[ws] = (await body(req)).interval;
    delete cancelled[ws];
    if (process.env.DEMO_PAY === "shopify") return json(res, { url: `/app/workspace/?id=${ws}&tab=settings&section=billing&billing=shopify&charge_id=1` });
    return json(res, { url: `/app/workspace/?id=${ws}&tab=settings&section=billing&checkout=cs_test_demo` });
  }
  if (rest === "/billing/cancel") {
    cancelled[ws] = true;
    return json(res, billingOut(ws));
  }
  if (rest === "/billing/portal") {
    const { action } = await body(req);
    if (action === "month" || action === "year") bought[ws] = action;
    if (action === "cancel") cancelled[ws] = true;
    if (action === "manage") delete cancelled[ws];
    return json(res, { url: `/app/workspace/?id=${ws}&tab=settings&section=billing&billing=updated` });
  }
  // What the real API refuses for a plan (billing/plans.py), so a page that asks shows it.
  const plan = planOf(ws);
  if (!plan.full) {
    const figures = /^\/(metrics|sales|website|fixes|ask|insights|store|web-summary)/.test(rest);
    const refuse = (detail) => (console.log("402", rest, url.search), json(res, { detail }, 402));
    if (plan.name === "locked" && figures) return refuse("This workspace needs the Pro plan. Its data is kept. See Settings > Billing & Plan.");
    if (q.start && q.start < addDays(iso(today), -31)) return refuse("The Free plan shows the last 30 days. Older data is part of the Pro plan.");
    if (/^\/(fixes|client-report|reports\/)/.test(rest)) return refuse("This is part of the Pro plan.");
  }
  if (rest === "/google-ads") return json(res, connOut(ws));
  if (rest === "/connections/check") {
    const changed = LOST.length > 0 && !state.lostSeen?.[ws];
    if (changed) {
      (state.lostSeen ??= {})[ws] = true;
      if (LOST.includes("google")) state.conns[ws].status = "needs_reconnect";
      if (LOST.includes("meta")) metaOf(ws).status = "needs_reconnect";
    }
    return json(res, { changed });
  }
  if (rest.startsWith("/shopify/stores/") && req.method === "PUT") {
    const b = await body(req);
    if (typeof b.include_test_orders === "boolean") state.shopifyTestOrders = b.include_test_orders;
    return json(res, shopifyOut(ws));
  }
  if (rest === "/shopify" || rest.startsWith("/shopify/")) return json(res, shopifyOut(ws));
  if (rest === "/sales") return json(res, salesOut(ws, q));
  if (rest === "/website") return json(res, websiteOut(ws, q));
  if (rest === "/web-sources/available") return json(res, [{ login_id: "ga-login", email: "owner@northwind-outdoor.com", error: null, items: [{ id: "318274551", name: "Northwind Outdoor – GA4", account_name: "Northwind Outdoor", added: true }, { id: "402118870", name: "Northwind Blog", account_name: "Northwind Outdoor", added: false }] }]);
  if (rest === "/web-sources" || rest.startsWith("/web-sources/")) return json(res, webOut(ws));
  if (rest === "/google-ads/refresh") {
    state.conns[ws].accounts_refreshed_at = new Date().toISOString();
    return json(res, connOut(ws));
  }
  if (rest === "/google-ads/accounts") {
    const { accounts } = await body(req);
    for (const choice of accounts) {
      const here = state.conns[ws].accounts.find((a) => a.customer_id === choice.customer_id);
      if (!here || !choice.selected || here.selected) continue;
      const other = siblings(ws).find((w) => selectedIn(w, choice.customer_id));
      if (other && !choice.move) return json(res, { detail: `${here.name} is in ${state.workspaces[other].name}. Confirm moving it here (its history moves too).` }, 409);
      if (other) state.conns[other].accounts.find((a) => a.customer_id === choice.customer_id).selected = false;
    }
    for (const { move, ...choice } of accounts) Object.assign(state.conns[ws].accounts.find((a) => a.customer_id === choice.customer_id) ?? {}, choice);
    state.imports[ws] ??= Date.now();
    return json(res, connOut(ws));
  }
  if (rest === "/fixes" && req.method === "POST") {
    const b = await body(req);
    const c = (await runInsights({ candidates: true, inputs: fixInputs(ws, q) }, "getmatics.metrics.fixes")).find((x) => x.key === b.key);
    if (!c) return json(res, { detail: "The list has changed. Reload the page and try again." }, 409);
    (fixActs[ws] ??= []).unshift({ id: `f${Date.now()}`, status: b.action, acted_on: iso(today), snapshot: c, measured: [{ days: 28, cost: c.amount ?? 0, conversions: 0, value: 0 }, { days: 0, cost: 0, conversions: 0, value: 0 }] });
    return json(res, await fixesOut(ws, q));
  }
  if (rest === "/fixes") return json(res, await fixesOut(ws, q));
  if ((m = rest.match(/^\/fixes\/([^/]+)$/))) {
    fixActs[ws] = (fixActs[ws] ?? []).filter((a) => a.id !== m[1]);
    return json(res, await fixesOut(ws, q));
  }
  if (rest === "/targets" && req.method === "PUT") {
    const b = await body(req);
    if (["target_cpa", "monthly_budget", "target_cpl", "monthly_conversion_value", "monthly_revenue", "target_cpc"].some((k) => b[k] != null) && !b.currency) return json(res, { detail: "Give the currency of your money targets" }, 422);
    targetsState[ws] = { ...NO_TARGETS, ...b, updated_at: new Date().toISOString() };
    return json(res, targetsOut(ws));
  }
  if (rest === "/costs" && req.method === "PUT") {
    const b = await body(req);
    costsState[ws] = [...(costsState[ws] ?? []).filter((c) => c.currency !== b.currency), ...b.items.map((i) => ({ ...i, currency: b.currency }))];
    return json(res, costsOut(ws));
  }
  if (rest === "/costs") return json(res, costsOut(ws));
  if (rest === "/targets") return json(res, targetsOut(ws));
  if (rest === "/goals/progress") return json(res, goalProgressOut(ws));
  if (rest === "/conversion-outcomes" && req.method === "PUT") {
    const { items } = await body(req);
    mappingState[ws] = Object.fromEntries(items.map((i) => [String(i.conversion_action_id), i.outcome]));
    return json(res, outcomesOut(ws));
  }
  if (rest === "/conversion-outcomes") return json(res, outcomesOut(ws));
  if (/^\/sync\/jobs\/[^/]+\/retry$/.test(rest)) {
    extras(ws).retried = true;
    return json(res, syncOut(ws));
  }
  if (rest === "/sync/history") {
    const b = await body(req);
    extras(ws).paused[b.account] = b.paused;
    return json(res, syncOut(ws));
  }
  if (rest === "/sync") return json(res, withMeta(ws, syncOut(ws)));
  if (rest === "/meta-ads" || rest === "/meta-ads/refresh") return json(res, metaOut(ws));
  if (rest === "/meta-ads/accounts" && req.method === "PUT") {
    const { accounts } = await body(req);
    for (const c of accounts) Object.assign(metaOf(ws).accounts.find((a) => a.customer_id === c.customer_id) ?? {}, { selected: c.selected, history_months: c.history_months });
    return json(res, metaOut(ws));
  }
  if ((m = rest.match(/^\/meta-ads\/accounts\/([^/]+)\/conversion-events$/))) {
    const { events } = await body(req);
    const a = metaOf(ws).accounts.find((x) => x.customer_id === m[1]);
    if (a) a.conversion_events = events;
    return json(res, metaOut(ws));
  }
  if (rest.startsWith("/meta-ads/")) return json(res, metaOut(ws));
  if (rest === "/reports") return json(res, REPORTS.map(([name, title, kind]) => ({ name, title, kind })));
  if (rest.startsWith("/reports/")) {
    res.writeHead(200, { "Content-Type": "text/csv", "Content-Disposition": "attachment; filename=demo.csv" });
    return res.end("date,campaign,cost\n");
  }
  if (rest === "/client-report") {
    if (!CAPS.export.includes(DEMO_ROLE)) return json(res, { detail: "Your role cannot create client reports" }, 403);
    return json(res, await clientReport(ws, q.month));
  }
  if (rest === "/client-report/notes") {
    const b = await body(req);
    const clean = (v) => (v ?? "").trim() || null;
    return json(res, (reportNotes[`${ws}|${b.month}`] = { summary: clean(b.summary), next_steps: clean(b.next_steps), updated_at: new Date().toISOString() }));
  }
  const sc = scope(ws, q);
  if (rest === "/metrics/summary") return json(res, summary(sc));
  if (rest === "/metrics/trend") return json(res, trend(sc, q.granularity ?? "day", q.level ?? "campaign", q.split === "campaign"));
  if ((m = rest.match(/^\/metrics\/breakdown\/(\w+)$/))) return json(res, breakdown(sc, m[1]));
  if ((m = rest.match(/^\/metrics\/rank\/(\w+)$/))) return json(res, rank(sc, m[1], q));
  if (rest === "/metrics/insights" && SCENARIO === "agency" && state.workspaces[ws].demo) {
    const a = state.workspaces[ws].demo.alerts;
    const mk = (severity, n) => Array.from({ length: n }, (_, i) => ({ id: `${severity}${i}`, severity, title: "Demo alert" }));
    return json(res, { alerts: [...mk("critical", a.critical), ...mk("warning", a.warning)] });
  }
  // In-app questions: the real matcher (and Gemini, when GEMINI_API_KEY is set in the
  // environment) on the same demo figures.
  if (rest === "/ask" && req.method === "GET") return json(res, { ai: Boolean(process.env.GEMINI_API_KEY), remaining_today: process.env.GEMINI_API_KEY ? 30 : null, deeper: "", credits: planOf(ws).full ? null : demoCredits() });
  if (rest === "/ask" && req.method === "POST") {
    const b = await body(req);
    const iq = { ...q, start: b.start, end: b.end, account: b.account?.[0] };
    try {
      if (!plan.full && weeklyLeft + earned === 0) return json(res, { detail: "You have used your credits for this week. Pro includes more questions every day." }, 402);
      const out = await runInsights({ inputs: insightInputs(ws, iq), question: b.question, page: b.page, history: b.history }, "getmatics.ask");
      if (!plan.full && out.source !== "none") weeklyLeft ? weeklyLeft-- : earned--;
      return json(res, { ...out, credits: plan.full ? null : demoCredits() });
    } catch (err) {
      return json(res, { detail: `Questions need the backend's Python environment: ${err.message}` }, 501);
    }
  }
  if (rest === "/metrics/insights") {
    try {
      const out = await runInsights(insightInputs(ws, q));
      if (!plan.full) {
        // Same as insights.basic() in the backend: the three most urgent findings.
        const rank = ["critical", "warning", "opportunity", "info", "good"];
        const found = ["alerts", "recommendations"].flatMap((k) => out[k].filter((r) => r.severity !== "none").map((r) => [k, r]));
        const kept = [...found].sort((a, b) => rank.indexOf(a[1].severity) - rank.indexOf(b[1].severity)).slice(0, 3);
        for (const k of ["alerts", "recommendations"]) out[k] = kept.filter((x) => x[0] === k).map((x) => x[1]);
        out.limited = { shown: kept.length, hidden: found.length - kept.length, questions: out.questions.filter((x) => x.status !== "unavailable").length };
        out.questions = [];
      }
      const e = envelope(sc, [], null);
      return json(res, { ...out, platform: q.platform ?? null, accounts: e.accounts, data_quality: e.data_quality, warnings: [] });
    } catch (err) {
      return json(res, { detail: `Insights need the backend's Python environment (cd backend; uv sync): ${err.message}` }, 501);
    }
  }
  return json(res, { detail: "Not found" }, 404);
}

const TYPES = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".json": "application/json", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".txt": "text/plain", ".woff2": "font/woff2" };

async function serveStatic(res, pathname) {
  let file = normalize(join(ROOT, decodeURIComponent(pathname)));
  if (!file.startsWith(ROOT)) return json(res, { detail: "Not found" }, 404);
  try {
    if ((await stat(file)).isDirectory()) file = join(file, "index.html");
  } catch {
    file = join(ROOT, "404.html");
  }
  try {
    const data = await readFile(file);
    res.writeHead(200, { "Content-Type": TYPES[extname(file)] ?? "application/octet-stream" });
    res.end(data);
  } catch {
    res.writeHead(404);
    res.end("Not found");
  }
}

createServer(async (req, res) => {
  const url = new URL(req.url, `http://${req.headers.host}`);
  try {
    const signedOut = /(?:^|; )demo_signed_out=1/.test(req.headers.cookie ?? "");
    if (url.pathname === "/auth/login") return redirect(res, `/login/${url.search}`);
    if (url.pathname === "/auth/continue") return redirect(res, url.searchParams.get("next") ?? "/app/");
    // Our sign-in pages: any email and password work; "wrong" as the password or code fails.
    if (url.pathname.startsWith("/auth/password/")) {
      const step = url.pathname.split("/").pop();
      if (req.method === "GET") return json(res, { email: "maya@northwind.example" });
      const b = await body(req);
      if (b.password === "wrong") return json(res, { detail: "Wrong email or password.", code: "wrong" }, 400);
      if (b.code === "wrong") return json(res, { detail: "That code is not right. Check the newest email.", code: "code" }, 400);
      if (step === "signup") return json(res, { verify: true });
      if (step === "forgot" || step === "resend") return json(res, { sent: true });
      res.setHeader("Set-Cookie", "demo_signed_out=; Path=/; Max-Age=0");
      return json(res, { redirect: b.next ?? "/app/" });
    }
    if (url.pathname === "/auth/google") {
      res.setHeader("Set-Cookie", "demo_signed_out=; Path=/; Max-Age=0");
      return redirect(res, "/app/");
    }
    if (url.pathname === "/auth/logout") {
      res.setHeader("Set-Cookie", "demo_signed_out=1; Path=/");
      return redirect(res, "/");
    }
    if (signedOut && url.pathname.startsWith("/api/")) return json(res, { detail: "Not signed in" }, 401);
    if (url.pathname === "/integrations/shopify/connect") {
      const ws = url.searchParams.get("workspace_id");
      if (url.searchParams.get("setup") === "true") {
        // Onboarding: pretend Shopify approved, and continue to the Google Ads step.
        state.shopConnected = { ...(state.shopConnected ?? {}), [ws]: true };
        return redirect(res, `/app/workspace/?id=${ws}&setup=google&shopify=connected`);
      }
      return redirect(res, `/app/workspace/?id=${ws}&tab=data&shopify_error=not_set_up#shopify`);
    }
    if (url.pathname === "/integrations/google/connect") {
      const ws = url.searchParams.get("workspace_id");
      const product = url.searchParams.get("product");
      state.webConnected = { ...(state.webConnected ?? {}), [ws]: true };
      return redirect(res, `/app/workspace/?id=${ws}&tab=data&google_web=${product}:connected#${product}`);
    }
    if (url.pathname === "/integrations/meta-ads/connect") {
      const ws = url.searchParams.get("workspace_id");
      const account = (customer_id, name) => ({ customer_id, name, business_name: null, level: 0, selected: false, history_months: 6, conversion_events: null });
      metaState[ws] = { status: "connected", connected_at: new Date().toISOString(), accounts: [account("101010101010101", "Northwind Outdoor (Meta)"), account("202020202020202", "Lakeside Cafe")] };
      return redirect(res, `/app/workspace/?id=${ws}&meta_ads=connected`);
    }
    if (url.pathname === "/integrations/google-ads/connect") {
      const ws = url.searchParams.get("workspace_id");
      for (const w of orgOf(ws).workspaces) Object.assign(state.conns[w], { status: "connected", google_email: "ads@northwind.example", connected_at: new Date().toISOString(), accounts_refreshed_at: new Date().toISOString() });
      return redirect(res, `/app/workspace/?id=${ws}&google_ads=connected`);
    }
    if (url.pathname.startsWith("/api/")) return await api(req, res, url);
    return await serveStatic(res, url.pathname);
  } catch (err) {
    console.error(err);
    json(res, { detail: String(err) }, 500);
  }
}).listen(PORT, () => console.log(`getmatics demo (${SCENARIO}) on http://localhost:${PORT}`));
