"use client";

import type { ReactNode } from "react";
import { IconCheck, IconChevronDown, IconLayers } from "./icons";
import { Popover } from "./Popover";
import { toNum, Value } from "@/lib/format";

export type Tone = "neutral" | "good" | "busy" | "warn" | "bad";

export function Chip({
  tone = "neutral",
  dot = false,
  children,
  title,
}: {
  tone?: Tone;
  dot?: boolean;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span className={`chip ${tone === "neutral" ? "" : `chip-${tone}`}`} title={title}>
      {dot && <span className="dot" />}
      {children}
    </span>
  );
}

export function Progress({ value, tone, large }: { value: number; tone?: "done" | "warn"; large?: boolean }) {
  const v = Math.max(0, Math.min(100, value));
  return (
    <div
      className={`progress ${tone ?? ""} ${large ? "lg" : ""}`}
      role="progressbar"
      aria-valuenow={Math.round(v)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div style={{ width: `${v}%` }} />
    </div>
  );
}

export function Skeleton({ h = 16, w = "100%", r }: { h?: number; w?: number | string; r?: number }) {
  return <div className="skeleton" style={{ height: h, width: w, borderRadius: r }} />;
}

export function Note({
  tone = "neutral",
  icon,
  title,
  children,
  action,
}: {
  tone?: Tone;
  icon?: ReactNode;
  title?: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
}) {
  const cls = tone === "neutral" ? "" : tone;
  return (
    <div className={`note ${cls}`} role={tone === "bad" ? "alert" : undefined}>
      {icon && <span className={`icon-sq ${tone === "busy" ? "accent" : tone === "neutral" ? "" : tone}`}>{icon}</span>}
      <div className="grow">
        {title && <div style={{ fontWeight: 500 }}>{title}</div>}
        {children && <div className="small ink-2">{children}</div>}
      </div>
      {action}
    </div>
  );
}

export function Empty({
  icon,
  title,
  children,
  action,
}: {
  icon?: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      {icon && <span className="icon-sq lg">{icon}</span>}
      <h2>{title}</h2>
      {children && <p>{children}</p>}
      {action}
    </div>
  );
}

/**
 * Change against the previous period. Lower-is-better metrics flip colours; neutral
 * metrics (spend, volume) stay grey; a base under 5 reads "was N" instead of a percentage.
 */
export function Delta({
  current,
  previous,
  changePct,
  direction,
  count = false,
  base = "vs prev.",
  formatPrev,
}: {
  current: Value;
  previous: Value;
  changePct: Value;
  direction: "up" | "down" | "neutral";
  /** A count metric: a previous value under 5 reads "was N", never a big percentage. */
  count?: boolean;
  base?: string;
  formatPrev?: (v: Value) => string;
}) {
  const prev = toNum(previous);
  const cur = toNum(current);
  const show = (v: number) => (formatPrev ? formatPrev(v) : v.toLocaleString());
  if (prev === null || cur === null) return <span className="delta neutral">no earlier data</span>;
  const p = toNum(changePct);
  if (p === null || (count && Math.abs(prev) < 5)) {
    return <span className="delta neutral">was {show(prev)}</span>;
  }
  const flat = Math.abs(p) < 0.05;
  const up = p > 0;
  let tone = "neutral";
  if (!flat && direction !== "neutral") tone = (direction === "up") === up ? "good" : "bad";
  const arrow = flat ? "→" : up ? "▲" : "▼";
  return (
    <span className={`delta ${tone}`} title={`Previous period: ${show(prev)}`}>
      {arrow} {Math.abs(p).toLocaleString(undefined, { maximumFractionDigits: 1 })}%
      <span className="base">{base}</span>
    </span>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
}: {
  value: T;
  options: { value: T; label: string }[];
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.value} aria-pressed={value === o.value} onClick={() => onChange(o.value)} title={o.label}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export interface AccountOption {
  id: string;
  name: string | null;
  currency?: string | null;
}

export function AccountFilter({
  accounts,
  value,
  onChange,
}: {
  accounts: AccountOption[];
  value: string;
  onChange: (id: string) => void;
}) {
  if (accounts.length < 2) return null;
  const current = accounts.find((a) => a.id === value);
  return (
    <Popover
      trigger={(open, toggle) => (
        <button className="pill-btn" aria-expanded={open} onClick={toggle}>
          <IconLayers />
          <span className="truncate">{current ? (current.name ?? current.id) : "All accounts"}</span>
          <IconChevronDown />
        </button>
      )}
    >
      {(close) => (
        <div style={{ minWidth: 260 }}>
          <button
            className="menu-item"
            onClick={() => {
              onChange("");
              close();
            }}
          >
            All accounts
            {!value && <IconCheck className="check" />}
          </button>
          <div className="menu-sep" />
          {accounts.map((a) => (
            <button
              key={a.id}
              className="menu-item tall"
              onClick={() => {
                onChange(a.id);
                close();
              }}
            >
              <span className="grow">
                <span className="truncate" style={{ display: "block" }}>
                  {a.name ?? a.id}
                </span>
                <span className="xsmall muted tabular">
                  {a.id}
                  {a.currency ? ` · ${a.currency}` : ""}
                </span>
              </span>
              {value === a.id && <IconCheck className="check" />}
            </button>
          ))}
        </div>
      )}
    </Popover>
  );
}

export function initials(name: string | null | undefined): string {
  if (!name) return "?";
  const words = name.trim().split(/\s+/).filter(Boolean);
  return ((words[0]?.[0] ?? "") + (words[1]?.[0] ?? "")).toUpperCase() || "?";
}
