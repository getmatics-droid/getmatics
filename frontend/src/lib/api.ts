export type Role = "owner" | "admin" | "analyst";

export type GoogleAdsStatus =
  | "not_connected"
  | "connected"
  | "needs_reconnect"
  | "error"
  | "disconnected";

export interface Workspace {
  id: string;
  organization_id: string;
  name: string;
  google_ads_status: GoogleAdsStatus;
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
}

export interface GoogleAdsConnection {
  workspace_id: string;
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
}

export interface AccountChoice {
  customer_id: string;
  selected: boolean;
  history_months: number;
}

export interface Organization {
  id: string;
  name: string;
  role: Role;
  workspaces: Workspace[];
}

export interface Me {
  id: string;
  email: string;
  first_name: string | null;
  last_name: string | null;
  organizations: Organization[];
}

export class NotSignedIn extends Error {}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    ...init,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
  });
  if (res.status === 401) throw new NotSignedIn();
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    const detail = typeof body.detail === "string" ? body.detail : "Something went wrong.";
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

function googleAds(workspaceId: string) {
  return `/api/workspaces/${encodeURIComponent(workspaceId)}/google-ads`;
}

export const api = {
  me: () => request<Me>("/api/me"),
  createOrganization: (name: string) =>
    request<Organization>("/api/organizations", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  createWorkspace: (organizationId: string, name: string) =>
    request<Workspace>(`/api/organizations/${organizationId}/workspaces`, {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  workspace: (workspaceId: string) =>
    request<Workspace>(`/api/workspaces/${encodeURIComponent(workspaceId)}`),
  googleAds: (workspaceId: string) => request<GoogleAdsConnection>(googleAds(workspaceId)),
  refreshGoogleAds: (workspaceId: string) =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId)}/refresh`, { method: "POST" }),
  saveGoogleAdsAccounts: (workspaceId: string, accounts: AccountChoice[]) =>
    request<GoogleAdsConnection>(`${googleAds(workspaceId)}/accounts`, {
      method: "PUT",
      body: JSON.stringify({ accounts }),
    }),
  disconnectGoogleAds: (workspaceId: string) =>
    request<GoogleAdsConnection>(googleAds(workspaceId), { method: "DELETE" }),
  googleAdsConnectUrl: (workspaceId: string) =>
    `/integrations/google-ads/connect?workspace_id=${encodeURIComponent(workspaceId)}`,
};
