import type { ReactNode } from "react";

export type Tone = "neutral" | "good" | "busy" | "warn" | "bad";

export function Pill({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`pill pill-${tone}`}>{children}</span>;
}

export function Progress({ value }: { value: number }) {
  return (
    <div className="progress" role="progressbar" aria-valuenow={value} aria-valuemin={0} aria-valuemax={100}>
      <div style={{ width: `${Math.max(0, Math.min(100, value))}%` }} />
    </div>
  );
}

export function Shell({ children, wide = false }: { children: ReactNode; wide?: boolean }) {
  return (
    <>
      <nav className="topbar">
        <div className={wide ? "topbar-inner wide" : "topbar-inner"}>
          <a className="brand" href="/app/">
            <span className="brand-mark">g</span> getmatics
          </a>
          <div className="topbar-links">
            <a href="/app/">Businesses</a>
            <a href="/auth/logout">Sign out</a>
          </div>
        </div>
      </nav>
      <main className={wide ? "wide" : undefined}>{children}</main>
    </>
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  return d.toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "never";
  return new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}
