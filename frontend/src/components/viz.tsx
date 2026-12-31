"use client";

/*
 * Charts and metric cards for Overview and Advertising.
 *
 * Interaction contract (Get Matics chart table, Dec 2026):
 *   hover      exact values, dates and percentages (every chart has a tooltip)
 *   click      opens the relevant detailed view (onPick / onOpen)
 *   legend     shows or hides a series (Legend + hidden set)
 *   date range all charts follow the page range (callers pass data for it)
 *   comparison previous period or previous year (page toolbar)
 *   export     PNG and PDF of the plot, CSV of the numbers (ChartCard menu)
 *   expand     full-screen view of one chart (ChartCard)
 *
 * Rules from the dataviz skill: one y-axis per plot (two measures become two stacked
 * plots, never a dual axis), thin marks with rounded data ends, 2 px gaps between
 * fills, text in text colours (never the series colour), identity never by colour alone.
 */

import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Change } from "@/lib/api";
import { toNum, Value } from "@/lib/format";
import { MetricDef } from "@/lib/metrics";
import { niceTicks } from "./charts";
import { IconClose, IconDownload, IconExpand, IconMore } from "./icons";
import { Popover } from "./Popover";
import { usePlan } from "@/lib/plan";

// ---------- shared ----------

export function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setW(e[0].contentRect.width));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

/** The height a chart may use: at least `min`, more when its card is taller (cards in a row are equally tall). */
function useFillHeight(ref: React.RefObject<HTMLElement | null>, min: number): number {
  const [h, setH] = useState(min);
  useEffect(() => {
    if (!ref.current) return;
    const ro = new ResizeObserver((e) => setH(Math.floor(e[0].contentRect.height)));
    ro.observe(ref.current);
    return () => ro.disconnect();
  }, [ref]);
  return Math.max(min, h);
}

function linePath(xs: number[], ys: (number | null)[]): string {
  let d = "";
  let pen = false;
  ys.forEach((y, i) => {
    if (y === null) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${xs[i].toFixed(1)},${y.toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** The same line with soft bends. Monotone: it passes through every point and never overshoots one. */
function smoothPath(xs: number[], ys: (number | null)[]): string {
  let d = "";
  const run = (from: number, to: number) => {
    const n = to - from;
    d += `M${xs[from].toFixed(1)},${ys[from]!.toFixed(1)}`;
    if (n === 0) return;
    const slope = Array.from({ length: n }, (_, i) => (ys[from + i + 1]! - ys[from + i]!) / (xs[from + i + 1] - xs[from + i]));
    const m = Array.from({ length: n + 1 }, (_, i) => {
      if (i === 0) return slope[0];
      if (i === n) return slope[n - 1];
      const [a, b] = [slope[i - 1], slope[i]];
      return a * b <= 0 ? 0 : (2 * a * b) / (a + b);
    });
    for (let i = 0; i < n; i++) {
      const [x0, x1, y0, y1] = [xs[from + i], xs[from + i + 1], ys[from + i]!, ys[from + i + 1]!];
      const h = (x1 - x0) / 3;
      d += `C${(x0 + h).toFixed(1)},${(y0 + m[i] * h).toFixed(1)} ${(x1 - h).toFixed(1)},${(y1 - m[i + 1] * h).toFixed(1)} ${x1.toFixed(1)},${y1.toFixed(1)}`;
    }
  };
  for (let i = 0; i < ys.length; i++) {
    if (ys[i] === null) continue;
    let end = i;
    while (end + 1 < ys.length && ys[end + 1] !== null) end++;
    run(i, end);
    i = end;
  }
  return d;
}

/** "▲ 12.4%" share of a value against a previous one, or null when not comparable. */
export function pctChange(cur: number | null, prev: number | null): number | null {
  if (cur === null || prev === null || prev === 0) return null;
  return ((cur - prev) / Math.abs(prev)) * 100;
}

export function fmtPct(p: number | null, digits = 1): string {
  if (p === null) return "—";
  return `${p > 0 ? "+" : ""}${p.toFixed(digits)}%`;
}

export interface CsvTable {
  headers: string[];
  rows: (string | number | null)[][];
}

function csvText(t: CsvTable): string {
  const cell = (v: string | number | null) => {
    if (v === null || v === undefined) return "";
    let s = String(v);
    // Spreadsheet formula injection: text starting with = + - @ is prefixed.
    if (typeof v === "string" && /^[=+\-@\t\r]/.test(s)) s = `'${s}`;
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  return [t.headers, ...t.rows].map((r) => r.map(cell).join(",")).join("\n");
}

function download(name: string, blob: Blob) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function downloadCsv(name: string, t: CsvTable) {
  download(`${name}.csv`, new Blob([csvText(t)], { type: "text/csv;charset=utf-8" }));
}

/** A standalone copy of an on-screen SVG: CSS variables and classes resolved to values. */
function resolvedSvg(svg: SVGSVGElement): { markup: string; width: number; height: number } {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const src = svg.querySelectorAll("*");
  const dst = clone.querySelectorAll("*");
  src.forEach((el, i) => {
    const cs = getComputedStyle(el);
    const d = dst[i] as SVGElement;
    for (const prop of ["fill", "stroke", "stop-color", "stop-opacity", "stroke-width", "stroke-dasharray", "opacity", "fill-opacity", "stroke-opacity", "font-size", "font-weight", "font-family"]) {
      const v = cs.getPropertyValue(prop);
      if (v) d.style.setProperty(prop, v);
    }
  });
  const box = svg.getBoundingClientRect();
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  clone.setAttribute("width", String(box.width));
  clone.setAttribute("height", String(box.height));
  return { markup: new XMLSerializer().serializeToString(clone), width: box.width, height: box.height };
}

async function exportPng(root: HTMLElement, title: string, name: string) {
  const svgs = [...root.querySelectorAll<SVGSVGElement>("svg.plot")];
  if (!svgs.length) return;
  const parts = svgs.map(resolvedSvg);
  const scale = 2;
  const pad = 24;
  const titleH = 40;
  const width = Math.max(...parts.map((p) => p.width)) + pad * 2;
  const height = parts.reduce((s, p) => s + p.height + 8, 0) + titleH + pad;
  const canvas = document.createElement("canvas");
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext("2d")!;
  ctx.scale(scale, scale);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = "#101A39";
  ctx.font = "600 15px Inter, system-ui, sans-serif";
  ctx.fillText(title, pad, pad + 8);
  let y = titleH;
  for (const p of parts) {
    const img = new Image();
    img.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(p.markup)}`;
    await img.decode();
    ctx.drawImage(img, pad, y, p.width, p.height);
    y += p.height + 8;
  }
  canvas.toBlob((b) => b && download(`${name}.png`, b), "image/png");
}

function exportPdf(root: HTMLElement, title: string, subtitle: string | undefined, csv: CsvTable | undefined) {
  const svgs = [...root.querySelectorAll<SVGSVGElement>("svg.plot")].map((s) => resolvedSvg(s).markup);
  const legend = root.querySelector(".donut-legend")?.outerHTML ?? "";
  const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
  const table = csv
    ? `<table><thead><tr>${csv.headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead><tbody>${csv.rows
        .map((r) => `<tr>${r.map((c) => `<td>${esc(c === null ? "—" : String(c))}</td>`).join("")}</tr>`)
        .join("")}</tbody></table>`
    : "";
  const w = window.open("", "_blank", "width=900,height=700");
  if (!w) return;
  w.document.write(`<!doctype html><html><head><title>${esc(title)}</title><style>
    body{font-family:Inter,system-ui,sans-serif;color:#13203b;margin:32px}
    h1{font-size:18px;color:#101A39;margin:0 0 4px} p{color:#64748b;font-size:12px;margin:0 0 16px}
    svg{display:block;margin:8px 0;max-width:100%} table{border-collapse:collapse;margin-top:16px;font-size:11px;width:100%}
    th,td{border-bottom:1px solid #e5e7eb;padding:5px 8px;text-align:left} td{font-variant-numeric:tabular-nums}
    .donut-legend{list-style:none;padding:0;font-size:12px} .donut-legend i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px}
    </style></head><body><h1>${esc(title)}</h1>${subtitle ? `<p>${esc(subtitle)}</p>` : ""}${svgs.join("")}${legend}${table}
    <script>window.onload=()=>{window.print()}</script></body></html>`);
  w.document.close();
}

// ---------- chart card: export, expand, click-through ----------

export function ChartCard({
  title,
  subtitle,
  extra,
  csv,
  filename,
  children,
  foot,
  bodyClass = "",
}: {
  title: string;
  subtitle?: string;
  extra?: ReactNode;
  /** Numbers behind the chart, for CSV / PDF export. */
  csv?: () => CsvTable;
  filename?: string;
  children: (expanded: boolean) => ReactNode;
  foot?: ReactNode;
  bodyClass?: string;
}) {
  const [expanded, setExpanded] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  const big = useRef<HTMLDivElement>(null);
  const name = filename ?? title.toLowerCase().replace(/[^a-z0-9]+/g, "-");
  useEffect(() => {
    if (!expanded) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setExpanded(false);
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [expanded]);

  const root = () => (expanded ? big.current : body.current);
  // Free does not export, so there is no menu (full screen has its own button).
  const canExport = usePlan().plan.full;
  const menu = canExport && (
    <Popover
      trigger={(open, toggle) => (
        <button className="btn btn-ghost btn-sm icon-btn" aria-expanded={open} onClick={toggle} aria-label={`More for ${title}`} title="Export">
          <IconMore />
        </button>
      )}
    >
      {(close) => (
        <div style={{ minWidth: 190 }}>
          <button className="menu-item" onClick={() => { const r = root(); if (r) void exportPng(r, title, name); close(); }}>
            <IconDownload /> Download PNG
          </button>
          <button className="menu-item" onClick={() => { const r = root(); if (r) exportPdf(r, title, subtitle, csv?.()); close(); }}>
            <IconDownload /> Save as PDF
          </button>
          {csv && (
            <button className="menu-item" onClick={() => { downloadCsv(name, csv()); close(); }}>
              <IconDownload /> Download CSV
            </button>
          )}
          <div className="menu-sep" />
          <button className="menu-item" onClick={() => { setExpanded(true); close(); }}>
            <IconExpand /> Full screen
          </button>
        </div>
      )}
    </Popover>
  );

  return (
    <section className="card chart-card">
      <div className="card-head">
        <div className="chart-title">
          <h2>{title}</h2>
          {subtitle && <div className="xsmall muted">{subtitle}</div>}
        </div>
        <div className="row chart-actions">
          {extra}
          <button className="btn btn-ghost btn-sm icon-btn hide-sm" onClick={() => setExpanded(true)} aria-label={`Expand ${title}`} title="Full screen">
            <IconExpand />
          </button>
          {menu}
        </div>
      </div>
      <div className={`card-body ${bodyClass}`} ref={body}>
        {!expanded && children(false)}
      </div>
      {foot && <div className="card-foot">{foot}</div>}
      {expanded &&
        createPortal(
          <div className="fullscreen-backdrop" onClick={() => setExpanded(false)}>
            <div className="fullscreen" role="dialog" aria-label={title} onClick={(e) => e.stopPropagation()}>
              <div className="card-head">
                <div>
                  <h2>{title}</h2>
                  {subtitle && <div className="xsmall muted">{subtitle}</div>}
                </div>
                <div className="row" style={{ gap: 6 }}>
                  {extra}
                  {menu}
                  <button className="btn btn-secondary btn-sm" onClick={() => setExpanded(false)}>
                    <IconClose /> Close
                  </button>
                </div>
              </div>
              <div className="card-body" ref={big}>
                {children(true)}
              </div>
            </div>
          </div>,
          document.body,
        )}
    </section>
  );
}

// ---------- legend with toggles ----------

export interface LegendItem {
  key: string;
  label: string;
  color: string;
  dashed?: boolean;
}

export function Legend({ items, hidden, onToggle }: { items: LegendItem[]; hidden?: Set<string>; onToggle?: (key: string) => void }) {
  return (
    <div className="legend toggles" role="group" aria-label="Show or hide series">
      {items.map((i) => {
        const off = hidden?.has(i.key) ?? false;
        return (
          <button
            key={i.key}
            type="button"
            className={off ? "off" : ""}
            aria-pressed={!off}
            onClick={() => onToggle?.(i.key)}
            disabled={!onToggle}
            title={off ? `Show ${i.label}` : `Hide ${i.label}`}
          >
            <i className={i.dashed ? "dash" : ""} style={{ borderColor: i.color, background: i.dashed ? "transparent" : i.color }} />
            {i.label}
          </button>
        );
      })}
    </div>
  );
}

export function useToggleSet(initial: string[] = []): [Set<string>, (k: string) => void] {
  const [s, set] = useState(() => new Set(initial));
  return [
    s,
    (k) =>
      set((prev) => {
        const n = new Set(prev);
        if (n.has(k)) n.delete(k);
        else n.add(k);
        return n;
      }),
  ];
}

// ---------- line / area over time ----------

export interface Series {
  key: string;
  label: string;
  color: string;
  values: (number | null)[];
  /** Comparison series: dashed, no fill. */
  dashed?: boolean;
  /** Dates of a comparison series, for the tooltip. */
  labels?: string[];
}

export function LineChart({
  labels,
  series,
  hidden,
  format,
  axisFormat,
  labelFormat,
  tooltipLabel,
  height: minHeight = 240,
  area = true,
  openEnd = false,
  smooth = false,
  onPick,
}: {
  labels: string[];
  series: Series[];
  hidden?: Set<string>;
  format: (v: number | null) => string;
  axisFormat: (v: number) => string;
  labelFormat: (s: string) => string;
  tooltipLabel?: (s: string) => string;
  height?: number;
  area?: boolean;
  /** The last point is today, still counting: drawn dashed, so it never reads as a drop. */
  openEnd?: boolean;
  /** Soft bends and a stronger fill (the Overview). */
  smooth?: boolean;
  onPick?: (index: number) => void;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const height = useFillHeight(ref, minHeight);
  const [hover, setHover] = useState<number | null>(null);
  const shown = series.filter((s) => !hidden?.has(s.key));
  const n = labels.length;
  const padL = 4;
  const padR = 52;
  const padT = 12;
  const padB = 26;
  const geo = useMemo(() => {
    const vals = shown.flatMap((s) => s.values.map((v) => v ?? 0));
    const ticks = niceTicks(Math.max(0, ...vals));
    const top = ticks[ticks.length - 1] || 1;
    const innerW = Math.max(10, width - padL - padR);
    const innerH = height - padT - padB;
    const x = (i: number) => padL + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
    const y = (v: number) => padT + innerH - (v / top) * innerH;
    return { ticks, x, y, innerW, innerH };
  }, [shown, width, height, n]);
  if (n === 0) return null;
  const path = smooth ? smoothPath : linePath;
  const xs = labels.map((_, i) => geo.x(i));
  const labelEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(geo.innerW / 80))));
  const main = shown.find((s) => !s.dashed);

  function onMove(e: React.PointerEvent) {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const i = n <= 1 ? 0 : Math.round(((e.clientX - rect.left - padL) / geo.innerW) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  }
  const tipX = hover !== null ? Math.min(Math.max(xs[hover], 90), width - 90) : 0;
  const cur = hover !== null && main ? main.values[hover] : null;
  const cmp = hover !== null ? shown.find((s) => s.dashed)?.values[hover] ?? null : null;

  return (
    <div className={`chart ${onPick ? "clickable" : ""}`} ref={ref} style={{ minHeight }} onPointerMove={onMove} onPointerLeave={() => setHover(null)} onClick={() => hover !== null && onPick?.(hover)}>
      {width > 0 && (
        <svg className="plot" width={width} height={height} role="img" aria-label={`${series.map((s) => s.label).join(", ")} over time`}>
          <defs>
            {shown.map((s) => (
              <linearGradient key={s.key} id={`fill-${s.key}`} x1="0" x2="0" y1="0" y2="1">
                <stop offset="0%" stopColor={s.color} stopOpacity={smooth ? 0.2 : 0.12} />
                <stop offset="100%" stopColor={s.color} stopOpacity={0} />
              </linearGradient>
            ))}
          </defs>
          {geo.ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={padL} x2={padL + geo.innerW} y1={geo.y(t)} y2={geo.y(t)} />
              <text className="axis" x={width - padR + 8} y={geo.y(t) + 4}>
                {axisFormat(t)}
              </text>
            </g>
          ))}
          {labels.map((l, i) =>
            i % labelEvery === 0 && !(i !== n - 1 && n - 1 - i < labelEvery / 2 && i !== 0 && false) ? (
              <text key={l} className="axis" x={xs[i]} y={height - 6} textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}>
                {labelFormat(l)}
              </text>
            ) : null,
          )}
          {shown.map((s) => {
            const ys = s.values.slice(0, n).map((v) => (v === null ? null : geo.y(v)));
            const open = openEnd && !s.dashed && n > 2 && ys[n - 1] !== null && ys[n - 2] !== null;
            const end = open ? n - 2 : n - 1;
            const full = area && !s.dashed && n > 1 && ys.every((y) => y !== null);
            return (
              <g key={s.key}>
                {full && <path d={`${path(xs, ys.slice(0, end + 1))}L${xs[end].toFixed(1)},${padT + geo.innerH}L${xs[0].toFixed(1)},${padT + geo.innerH}Z`} fill={`url(#fill-${s.key})`} />}
                <path
                  d={path(xs, ys.slice(0, end + 1))}
                  fill="none"
                  stroke={s.dashed ? "var(--muted)" : s.color}
                  strokeOpacity={s.dashed ? 0.6 : 1}
                  strokeWidth={s.dashed ? 1.5 : 2}
                  strokeDasharray={s.dashed ? "4 4" : undefined}
                  strokeLinejoin="round"
                />
                {open && <path d={`M${xs[end].toFixed(1)},${ys[end]!.toFixed(1)}L${xs[n - 1].toFixed(1)},${ys[n - 1]!.toFixed(1)}`} fill="none" stroke={s.color} strokeOpacity={0.55} strokeWidth={1.5} strokeDasharray="3 4" />}
                {n === 1 && ys[0] !== null && <circle cx={xs[0]} cy={ys[0]!} r={4} fill={s.color} />}
              </g>
            );
          })}
          {hover !== null && (
            <g>
              <line x1={xs[hover]} x2={xs[hover]} y1={padT} y2={padT + geo.innerH} stroke="var(--line-strong)" />
              {shown.map((s) => {
                const v = s.values[hover];
                return v === null || v === undefined ? null : (
                  <circle key={s.key} cx={xs[hover]} cy={geo.y(v)} r={4} fill="var(--card)" stroke={s.dashed ? "var(--muted)" : s.color} strokeWidth={2} />
                );
              })}
            </g>
          )}
        </svg>
      )}
      {hover !== null && (
        <div className="tooltip" style={{ left: tipX, top: padT }}>
          <div className="tt-muted">{(tooltipLabel ?? labelFormat)(labels[hover])}{openEnd && hover === n - 1 ? " · so far today" : ""}</div>
          {shown.map((s) => (
            <div className="tt-row" key={s.key}>
              <span>
                <i className="tt-dot" style={{ background: s.dashed ? "var(--muted)" : s.color }} />
                {s.dashed && s.labels?.[hover] ? `${s.label} (${(tooltipLabel ?? labelFormat)(s.labels[hover])})` : s.label}
              </span>
              <span className="tabular">{format(s.values[hover] ?? null)}</span>
            </div>
          ))}
          {cur !== null && cmp !== null && pctChange(cur, cmp) !== null && (
            <div className="tt-row tt-muted">
              <span>Change</span>
              <span className="tabular">{fmtPct(pctChange(cur, cmp))}</span>
            </div>
          )}
          {onPick && <div className="tt-muted xsmall" style={{ marginTop: 4 }}>Click for details</div>}
        </div>
      )}
    </div>
  );
}

// ---------- vertical bars (one series) ----------

export function ColumnChart({
  labels,
  values,
  color,
  format,
  axisFormat,
  labelFormat = (s) => s,
  tooltipLabel,
  height: minHeight = 180,
  share = false,
  highlight = "max",
  showAxis = true,
  onPick,
}: {
  labels: string[];
  values: (number | null)[];
  color: string;
  format: (v: number | null) => string;
  axisFormat?: (v: number) => string;
  labelFormat?: (s: string) => string;
  tooltipLabel?: (s: string) => string;
  height?: number;
  /** Label each bar with its share of the total (day-of-week style). */
  share?: boolean;
  highlight?: "max" | "none";
  showAxis?: boolean;
  onPick?: (index: number) => void;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const height = useFillHeight(ref, minHeight);
  const [hover, setHover] = useState<number | null>(null);
  const n = labels.length;
  const padL = 2;
  const padR = showAxis && axisFormat ? 52 : 2;
  const padT = share ? 20 : 10;
  const padB = 24;
  const total = values.reduce<number>((s, v) => s + Math.max(0, v ?? 0), 0);
  const ticks = niceTicks(Math.max(0, ...values.map((v) => v ?? 0)));
  const top = ticks[ticks.length - 1] || 1;
  const innerW = Math.max(10, width - padL - padR);
  const innerH = height - padT - padB;
  const slot = innerW / Math.max(1, n);
  const barW = Math.max(2, Math.min(36, slot - 4));
  const maxI = values.reduce<number>((best, v, i) => ((v ?? -1) > (values[best] ?? -1) ? i : best), 0);
  const y = (v: number) => padT + innerH - (v / top) * innerH;
  const labelEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(innerW / 44))));

  return (
    <div className={`chart ${onPick ? "clickable" : ""}`} ref={ref} style={{ minHeight }} onPointerLeave={() => setHover(null)}>
      {width > 0 && (
        <svg className="plot" width={width} height={height} role="img" aria-label="Bar chart">
          {showAxis && axisFormat &&
            ticks.map((t) => (
              <g key={t}>
                <line className="grid" x1={padL} x2={padL + innerW} y1={y(t)} y2={y(t)} />
                <text className="axis" x={width - padR + 8} y={y(t) + 4}>
                  {axisFormat(t)}
                </text>
              </g>
            ))}
          {!axisFormat && <line className="grid" x1={padL} x2={padL + innerW} y1={padT + innerH} y2={padT + innerH} />}
          {labels.map((l, i) => {
            const v = values[i];
            const cx = padL + slot * i + slot / 2;
            const h = v === null ? 0 : Math.max(v > 0 ? 3 : 0, (Math.max(0, v) / top) * innerH);
            const lit = highlight === "max" && i === maxI && (v ?? 0) > 0;
            const r = Math.min(4, barW / 2, h);
            const x0 = cx - barW / 2;
            const yb = padT + innerH;
            const d = h > 0 ? `M${x0},${yb}V${yb - h + r}Q${x0},${yb - h} ${x0 + r},${yb - h}H${x0 + barW - r}Q${x0 + barW},${yb - h} ${x0 + barW},${yb - h + r}V${yb}Z` : "";
            return (
              <g key={l + i} onPointerEnter={() => setHover(i)} onClick={() => onPick?.(i)} style={{ cursor: onPick ? "pointer" : undefined }}>
                <rect x={padL + slot * i} y={padT} width={slot} height={innerH} fill="transparent" />
                {d && <path d={d} fill={color} fillOpacity={lit ? 1 : highlight === "none" ? (hover === i ? 1 : 0.8) : hover === i ? 0.75 : 0.42} />}
                {v === null && <line x1={x0} x2={x0 + barW} y1={yb - 1} y2={yb - 1} stroke="var(--line-strong)" strokeDasharray="2 2" />}
                {share && total > 0 && v !== null && (
                  <text className="axis strong" x={cx} y={yb - h - 6} textAnchor="middle">
                    {Math.round((Math.max(0, v) / total) * 100)}%
                  </text>
                )}
                {i % labelEvery === 0 && (
                  <text className="axis" x={cx} y={height - 6} textAnchor="middle">
                    {labelFormat(l)}
                  </text>
                )}
              </g>
            );
          })}
        </svg>
      )}
      {hover !== null && (
        <div className="tooltip" style={{ left: Math.min(Math.max(padL + slot * hover + slot / 2, 80), width - 80), top: padT }}>
          <div className="tt-muted">{(tooltipLabel ?? labelFormat)(labels[hover])}</div>
          <div className="tt-value">{format(values[hover])}</div>
          {total > 0 && values[hover] !== null && <div className="tt-muted">{((Math.max(0, values[hover] ?? 0) / total) * 100).toFixed(1)}% of total</div>}
          {values[hover] === null && <div className="tt-muted">No data for this period</div>}
        </div>
      )}
    </div>
  );
}

// ---------- donut ----------

export interface Slice {
  key: string;
  label: string;
  value: number;
  display: string;
  color: string;
  sub?: string;
}

export function Donut({
  items,
  center,
  centerLabel,
  size = 180,
  onPick,
  pickLabel = "Click to open",
}: {
  items: Slice[];
  center: string;
  centerLabel: string;
  size?: number;
  onPick?: (key: string) => void;
  pickLabel?: string;
}) {
  const [hover, setHover] = useState<string | null>(null);
  const total = items.reduce((s, i) => s + Math.max(0, i.value), 0);
  const r = size / 2;
  const stroke = Math.max(16, size * 0.15);
  const rr = r - stroke / 2;
  const circ = 2 * Math.PI * rr;
  const gap = items.filter((i) => i.value > 0).length > 1 ? 2 : 0;
  let acc = 0;
  const h = items.find((i) => i.key === hover);
  const share = (v: number) => (total > 0 ? (Math.max(0, v) / total) * 100 : 0);
  return (
    <div className="donut-wrap">
      <div className="donut" style={{ width: size, height: size }} onPointerLeave={() => setHover(null)}>
        <svg className="plot" width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${centerLabel}: ${items.map((i) => `${i.label} ${i.display}`).join(", ")}`}>
          <circle cx={r} cy={r} r={rr} fill="none" stroke="var(--soft)" strokeWidth={stroke} />
          {total > 0 &&
            items.map((i) => {
              const len = (Math.max(0, i.value) / total) * circ;
              const off = acc;
              acc += len;
              if (len <= 0) return null;
              return (
                <circle
                  key={i.key}
                  cx={r}
                  cy={r}
                  r={rr}
                  fill="none"
                  stroke={i.color}
                  strokeWidth={hover === i.key ? stroke + 4 : stroke}
                  strokeDasharray={`${Math.max(0.5, len - gap)} ${circ}`}
                  strokeDashoffset={-off}
                  transform={`rotate(-90 ${r} ${r})`}
                  opacity={hover && hover !== i.key ? 0.45 : 1}
                  style={{ cursor: onPick ? "pointer" : undefined, transition: "opacity .15s" }}
                  onPointerEnter={() => setHover(i.key)}
                  onClick={() => onPick?.(i.key)}
                />
              );
            })}
          <text x={r} y={r - 2} textAnchor="middle" className="donut-value">
            {h ? h.display : center}
          </text>
          <text x={r} y={r + 18} textAnchor="middle" className="axis">
            {h ? `${share(h.value).toFixed(1)}% · ${h.label.length > 18 ? h.label.slice(0, 17) + "…" : h.label}` : centerLabel}
          </text>
        </svg>
      </div>
      <ul className="donut-legend">
        {items.map((i) => (
          <li key={i.key} className={hover === i.key ? "on" : ""} onPointerEnter={() => setHover(i.key)} onPointerLeave={() => setHover(null)}>
            <button type="button" onClick={() => onPick?.(i.key)} disabled={!onPick} title={onPick ? pickLabel : undefined}>
              <i style={{ background: i.color }} />
              <span className="grow" style={{ minWidth: 0 }}>
                <span className="truncate" style={{ display: "block" }}>
                  {i.label}
                </span>
                {i.sub && <span className="xsmall muted truncate" style={{ display: "block" }}>{i.sub}</span>}
              </span>
              <span className="tabular donut-num">
                {i.display}
                <span className="xsmall muted"> {share(i.value).toFixed(1)}%</span>
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---------- horizontal bars (ranked list) ----------

export function HBars({
  items,
  color,
  onPick,
}: {
  items: { key: string; label: string; value: number | null; display: string; title?: string }[];
  color: string;
  onPick?: (key: string) => void;
}) {
  const max = Math.max(0, ...items.map((i) => i.value ?? 0));
  return (
    <div className="hbars">
      {items.map((i, idx) => (
        <button type="button" key={i.key} className="hbar-row" onClick={() => onPick?.(i.key)} disabled={!onPick} title={i.title ?? `${i.label}: ${i.display}`}>
          <span className="truncate hbar-label">{i.label}</span>
          <span className="hbar-track">
            <span className="hbar-fill" style={{ width: `${max > 0 ? Math.max(2, ((i.value ?? 0) / max) * 100) : 0}%`, background: color, opacity: idx === 0 ? 1 : 0.5 }} />
          </span>
          <span className="tabular hbar-val">{i.display}</span>
        </button>
      ))}
    </div>
  );
}

/** Width of a bar under a table name: its share of one full bar, the same length in every row. */
export function barWidth(share: number): string {
  return `calc(min(100%, 280px) * ${Math.max(0, Math.min(1, share)).toFixed(4)})`;
}

// ---------- sparkline ----------

export function Spark({ values, color, width = 72, height = 22, area = false }: { values: (number | null)[]; color: string; width?: number; height?: number; area?: boolean }) {
  const v = values.map((x) => x ?? 0);
  if (v.length < 2 || v.every((x) => x === 0)) {
    return (
      <svg width={width} height={height} aria-hidden="true">
        <line x1={0} x2={width} y1={height - 2} y2={height - 2} stroke="var(--line-strong)" strokeWidth={1.5} />
      </svg>
    );
  }
  const max = Math.max(...v);
  const min = Math.min(0, ...v);
  const span = max - min || 1;
  const xs = v.map((_, i) => (i / (v.length - 1)) * width);
  const ys = v.map((y) => height - 2 - ((y - min) / span) * (height - 4));
  const d = linePath(xs, ys);
  return (
    <svg width={width} height={height} aria-hidden="true" style={{ overflow: "visible" }}>
      {area && <path d={`${d}L${width},${height}L0,${height}Z`} fill={color} fillOpacity={0.14} />}
      <path d={d} fill="none" stroke={color} strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  );
}

// ---------- metric card ----------

export function StatCard({
  label,
  value,
  exact,
  change,
  def,
  currency,
  color,
  spark,
  compareLabel,
  sub,
  tip,
  onClick,
  active,
  tone,
  period,
}: {
  label: string;
  value: string;
  exact?: string;
  change?: Change | null;
  def?: MetricDef;
  currency?: string | null;
  color: string;
  spark?: (number | null)[];
  compareLabel: string;
  /** Replaces the change line (for example "29% of total spend"). */
  sub?: ReactNode;
  tip?: string;
  onClick?: () => void;
  active?: boolean;
  /** Profit is navy, ad spend peach, growth green; everything else stays quiet. */
  tone?: "profit" | "spend" | "good";
  /** A second line under the label, for example "Last 30 days". */
  period?: string;
}) {
  const Tag = onClick ? "button" : "div";
  return (
    <Tag
      className={`stat-card ${tone ?? ""} ${active ? "active" : ""}`}
      style={{ ["--tint" as string]: color }}
      onClick={onClick}
      aria-pressed={onClick ? !!active : undefined}
      title={[tip, exact ? `Exact: ${exact}` : null].filter(Boolean).join("\n") || undefined}
    >
      <span className="stat-card-label">{label}</span>
      {period && <span className="stat-card-period">{period}</span>}
      <span className="stat-card-row">
        <span className="stat-card-value">{value}</span>
        {spark && spark.length > 1 && (
          <span className="stat-card-spark" aria-hidden="true">
            <Spark values={spark} color={color} width={72} height={24} />
          </span>
        )}
      </span>
      <span className="stat-card-foot">
        {sub ?? <DeltaPill change={change ?? null} def={def} currency={currency ?? null} />}
        {!sub && <span className="stat-card-base">{compareLabel}</span>}
      </span>
    </Tag>
  );
}

/** Change as a small pill. Spend and volume stay neutral; lower-is-better metrics flip. */
export function DeltaPill({ change, def, currency }: { change: Change | null; def?: MetricDef; currency: string | null }) {
  if (!change) return <span className="delta-pill neutral">—</span>;
  const cur = toNum(change.current as Value);
  const prev = toNum(change.previous as Value);
  const p = toNum(change.change_pct as Value);
  const show = (v: number) => (def ? def.fmt(v, currency) : v.toLocaleString());
  if (cur === null || prev === null) return <span className="delta-pill neutral">no earlier data</span>;
  if (p === null || (def?.count && Math.abs(prev) < 5)) return <span className="delta-pill neutral">was {show(prev)}</span>;
  const flat = Math.abs(p) < 0.05;
  const up = p > 0;
  const direction = def?.direction ?? "neutral";
  const tone = flat || direction === "neutral" ? "neutral" : (direction === "up") === up ? "good" : "bad";
  return (
    <span className={`delta-pill ${tone}`} title={`Before: ${show(prev)}`}>
      {flat ? "→" : up ? "↑" : "↓"} {Math.abs(p).toLocaleString(undefined, { maximumFractionDigits: 1 })}%
    </span>
  );
}

/** A count compared with an earlier count, as a Change. */
export function countChange(cur: number | null | undefined, prev: number | null | undefined): Change | null {
  if (cur === null || cur === undefined) return null;
  const p = prev ?? null;
  return { current: cur, previous: p, change: p === null ? null : cur - p, change_pct: p ? Math.round(((cur - p) / p) * 1000) / 10 : null } as Change;
}
