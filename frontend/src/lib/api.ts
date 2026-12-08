export type Role = "owner" | "admin" | "analyst";

export interface Workspace {
  id: string;
  organization_id: string;
  name: string;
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
};
