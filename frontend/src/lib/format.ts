// Number, money and date formatting shared by every screen, so a number reads the same
// everywhere it appears. Compact values truncate (never round up): 999,999 -> 999.9K.

export type Value = number | string | null | undefined;

export function toNum(v: Value): number | null {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

function truncate(n: number, digits: number): number {
  const f = 10 ** digits;
  return Math.trunc(n * f) / f;
}

/** 1234 -> 1.2K, 999999 -> 999.9K, 5234000 -> 5.2M (truncated, not rounded). */
export function compact(n: number): string {
  const abs = Math.abs(n);
  const sign = n < 0 ? "-" : "";
  if (abs >= 1e9) return `${sign}${trimZero(truncate(abs / 1e9, 1))}B`;
  if (abs >= 1e6) return `${sign}${trimZero(truncate(abs / 1e6, 1))}M`;
  if (abs >= 1e4) return `${sign}${trimZero(truncate(abs / 1e3, 1))}K`;
  return `${sign}${abs.toLocaleString(undefined, { maximumFractionDigits: abs < 10 ? 2 : 0 })}`;
}

function trimZero(n: number): string {
  return n.toLocaleString(undefined, { maximumFractionDigits: 1 });
}

export function symbolFor(currency: string | null): string {
  if (!currency) return "";
  try {
    const parts = new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      currencyDisplay: "narrowSymbol",
    }).formatToParts(0);
    return parts.find((p) => p.type === "currency")?.value ?? currency;
  } catch {
    return currency;
  }
}

export function money(v: Value, currency: string | null, opts: { compact?: boolean } = {}): string {
  const n = toNum(v);
  if (n === null) return "—";
  if (opts.compact && Math.abs(n) >= 1e4) {
    const sym = symbolFor(currency);
    return `${n < 0 ? "-" : ""}${sym}${compact(Math.abs(n))}`;
  }
  try {
    return n.toLocaleString(undefined, {
      style: "currency",
      currency: currency ?? "USD",
      currencyDisplay: "narrowSymbol",
      minimumFractionDigits: Math.abs(n) >= 1000 ? 0 : 2,
      maximumFractionDigits: Math.abs(n) >= 1000 ? 0 : 2,
    });
  } catch {
    return `${n.toFixed(2)} ${currency ?? ""}`.trim();
  }
}

/** Axis ticks: $0, $500, $1k, $2.5k, $1.2M. */
export function moneyAxis(v: number, currency: string | null): string {
  const sym = symbolFor(currency);
  if (v >= 1e6) return `${sym}${trimZero(v / 1e6)}M`;
  if (v >= 1e3) return `${sym}${trimZero(v / 1e3)}k`;
  return `${sym}${trimZero(v)}`;
}

export function countAxis(v: number): string {
  if (v >= 1e6) return `${trimZero(v / 1e6)}M`;
  if (v >= 1e3) return `${trimZero(v / 1e3)}k`;
  return trimZero(v);
}

export function moneyExact(v: Value, currency: string | null): string {
  const n = toNum(v);
  if (n === null) return "—";
  try {
    return n.toLocaleString(undefined, { style: "currency", currency: currency ?? "USD" });
  } catch {
    return `${n.toFixed(2)} ${currency ?? ""}`.trim();
  }
}

export function num(v: Value, digits = 0, opts: { compact?: boolean } = {}): string {
  const n = toNum(v);
  if (n === null) return "—";
  if (opts.compact && Math.abs(n) >= 1e4) return compact(n);
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

/** Ratios arrive as fractions (0.0345 -> 3.45%). */
export function pct(v: Value, digits = 2): string {
  const n = toNum(v);
  if (n === null) return "—";
  const p = n * 100;
  if (p > 0 && p < 0.1) return "<0.1%";
  return `${p.toFixed(digits)}%`;
}

export function times(v: Value): string {
  const n = toNum(v);
  if (n === null) return "—";
  return `${n.toFixed(2)}×`;
}

export function titleCase(s: string): string {
  return s
    .replaceAll("_", " ")
    .toLowerCase()
    .replace(/^\w/, (c) => c.toUpperCase());
}

// ---------- dates ----------

export function iso(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

export function parseDay(s: string): Date {
  const [y, m, d] = s.slice(0, 10).split("-").map(Number);
  return new Date(y, m - 1, d);
}

export function addDays(d: Date, n: number): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
}

export function daysBetween(a: string, b: string): number {
  return Math.round((parseDay(b).getTime() - parseDay(a).getTime()) / 86_400_000) + 1;
}

export function fmtDay(s: string | null | undefined, withYear = false): string {
  if (!s) return "—";
  const d = parseDay(s);
  const sameYear = d.getFullYear() === new Date().getFullYear();
  return d.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    ...(withYear || !sameYear ? { year: "numeric" } : {}),
  });
}

export function fmtRange(start: string, end: string): string {
  if (start === end) return fmtDay(start, true);
  const a = parseDay(start);
  const b = parseDay(end);
  const sameYear = a.getFullYear() === b.getFullYear();
  const left = a.toLocaleDateString(undefined, {
    day: "numeric",
    month: "short",
    ...(sameYear ? {} : { year: "numeric" }),
  });
  return `${left} – ${b.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}`;
}

export function fmtDateTime(s: string | null | undefined): string {
  if (!s) return "never";
  return new Date(s).toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function ago(s: string | null | undefined): string {
  if (!s) return "never";
  const mins = Math.round((Date.now() - new Date(s).getTime()) / 60_000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.round(mins / 60);
  if (h < 48) return `${h} h ago`;
  return `${Math.round(h / 24)} days ago`;
}

export function historyLabel(months: number, maxDaily = 37): string {
  if (months > maxDaily) return `${trimZero(months / 12)} years`;
  if (months % 12 === 0 && months >= 12) return `${months / 12} year${months === 12 ? "" : "s"}`;
  return `${months} months`;
}
