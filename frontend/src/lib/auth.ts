/** The sign-in pages' calls to backend auth/password.py. */

export type AuthAnswer = { redirect?: string; verify?: boolean; sent?: boolean; email?: string | null };

export class AuthProblem extends Error {
  constructor(
    message: string,
    readonly code: string,
  ) {
    super(message);
  }
}

export async function authPost(step: "login" | "signup" | "verify" | "resend" | "forgot" | "reset", body: object = {}): Promise<AuthAnswer> {
  let res: Response;
  try {
    res = await fetch(`/auth/password/${step}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
  } catch {
    throw new AuthProblem("Could not reach getmatics. Check your connection and try again.", "offline");
  }
  const data = await res.json().catch(() => ({}));
  if (res.ok) return data;
  if (res.status === 429 && typeof data.detail !== "string") throw new AuthProblem("Too many attempts. Wait a minute, then try again.", "wait");
  throw new AuthProblem(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.", data.code ?? (res.status === 410 ? "expired" : ""));
}

/** An address of a sign-in page or endpoint that keeps where the person was going. */
export function withNext(path: string, next: string | null, extra: Record<string, string> = {}): string {
  const query = new URLSearchParams(next ? { ...extra, next } : extra).toString();
  return query ? `${path}?${query}` : path;
}
