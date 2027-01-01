"use client";

import { ReactNode, useEffect, useMemo, useRef, useState } from "react";

export interface Point {
  label: string; // ISO date of the bucket
  value: number | null;
}

/** 4–5 round ticks from 0 (0, 1k, 2k…), never odd values like 2,103. */
export function niceTicks(max: number, count = 4): number[] {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let v = 0; v <= max + step * 0.001; v += step) ticks.push(Number(v.toPrecision(12)));
  if (ticks[ticks.length - 1] < max) ticks.push(Number((ticks[ticks.length - 1] + step).toPrecision(12)));
  return ticks;
}

function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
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

function path(xs: number[], ys: (number | null)[]): string {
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

/**
 * One metric over time in its entity colour, the previous period as a dashed grey line
 * behind it, an unfinished last bucket drawn dotted, hover shows a dark tooltip.
 */
export function TrendChart({
  points,
  previous,
  tone = "accent",
  format,
  axisFormat,
  labelFormat,
  unfinishedLast = false,
  height = 240,
}: {
  points: Point[];
  previous?: Point[];
  tone?: "accent" | "money";
  format: (v: number | null) => string;
  axisFormat: (v: number) => string;
  labelFormat: (iso: string) => string;
  unfinishedLast?: boolean;
  height?: number;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const color = tone === "money" ? "var(--money)" : "var(--accent)";
  const padL = 4;
  const padR = 48;
  const padT = 12;
  const padB = 26;
  const n = points.length;

  const geo = useMemo(() => {
    const vals = [...points, ...(previous ?? [])].map((p) => p.value ?? 0);
    const ticks = niceTicks(Math.max(0, ...vals));
    const top = ticks[ticks.length - 1] || 1;
    const innerW = Math.max(10, width - padL - padR);
    const innerH = height - padT - padB;
    const x = (i: number) => padL + (n <= 1 ? innerW / 2 : (i / (n - 1)) * innerW);
    const y = (v: number) => padT + innerH - (v / top) * innerH;
    return { ticks, x, y, innerW, innerH };
  }, [points, previous, width, height, n]);

  if (n === 0) return null;
  const xs = points.map((_, i) => geo.x(i));
  const ys = points.map((p) => (p.value === null ? null : geo.y(p.value)));
  const prevYs = previous?.slice(0, n).map((p) => (p.value === null ? null : geo.y(p.value)));
  const solidYs = unfinishedLast && n > 1 ? ys.map((y, i) => (i === n - 1 ? null : y)) : ys;
  const tailYs = unfinishedLast && n > 1 ? ys.map((y, i) => (i >= n - 2 ? y : null)) : null;
  const area =
    n > 1 && ys.every((y) => y !== null)
      ? `${path(xs, ys)}L${xs[n - 1].toFixed(1)},${padT + geo.innerH}L${xs[0].toFixed(1)},${padT + geo.innerH}Z`
      : null;
  const labelEvery = Math.max(1, Math.ceil(n / Math.max(2, Math.floor(geo.innerW / 90))));
  const gradId = `g-${tone}`;

  function onMove(e: React.PointerEvent) {
    const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
    const px = e.clientX - rect.left;
    const i = n <= 1 ? 0 : Math.round(((px - padL) / geo.innerW) * (n - 1));
    setHover(Math.max(0, Math.min(n - 1, i)));
  }

  const h = hover !== null ? points[hover] : null;
  const hp = hover !== null ? previous?.[hover] : undefined;
  return (
    <div className="chart" ref={ref} onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
      {width > 0 && (
        <svg height={height} role="img" aria-label="Trend chart">
          <defs>
            <linearGradient id={gradId} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor={color} stopOpacity={0.16} />
              <stop offset="100%" stopColor={color} stopOpacity={0} />
            </linearGradient>
          </defs>
          {geo.ticks.map((t) => (
            <g key={t}>
              <line className="grid" x1={padL} x2={padL + geo.innerW} y1={geo.y(t)} y2={geo.y(t)} />
              <text className="axis" x={width - padR + 8} y={geo.y(t) + 4}>
                {axisFormat(t)}
              </text>
            </g>
          ))}
          {points.map((p, i) =>
            i % labelEvery === 0 || i === n - 1 ? (
              (i === n - 1 && i % labelEvery !== 0 && (n - 1) % labelEvery < labelEvery / 2) ? null : (
                <text
                  key={p.label}
                  className="axis"
                  x={xs[i]}
                  y={height - 6}
                  textAnchor={i === 0 ? "start" : i === n - 1 ? "end" : "middle"}
                >
                  {labelFormat(p.label)}
                </text>
              )
            ) : null,
          )}
          {prevYs && (
            <path d={path(xs, prevYs)} fill="none" stroke="var(--muted)" strokeOpacity={0.55} strokeWidth={1.5} strokeDasharray="4 4" />
          )}
          {area && <path d={area} fill={`url(#${gradId})`} />}
          <path d={path(xs, solidYs)} fill="none" stroke={color} strokeWidth={2} strokeLinejoin="round" />
          {tailYs && <path d={path(xs, tailYs)} fill="none" stroke={color} strokeWidth={2} strokeDasharray="2 4" />}
          {n === 1 && ys[0] !== null && <circle cx={xs[0]} cy={ys[0]!} r={4} fill={color} />}
          {hover !== null && (
            <g>
              <line x1={xs[hover]} x2={xs[hover]} y1={padT} y2={padT + geo.innerH} stroke="var(--line-strong)" />
              {prevYs?.[hover] != null && <circle cx={xs[hover]} cy={prevYs[hover]!} r={3} fill="var(--card)" stroke="var(--muted)" strokeWidth={1.5} />}
              {ys[hover] !== null && <circle cx={xs[hover]} cy={ys[hover]!} r={4} fill="var(--card)" stroke={color} strokeWidth={2} />}
            </g>
          )}
        </svg>
      )}
      {h && hover !== null && (
        <div className="tooltip" style={{ left: Math.min(Math.max(xs[hover], 80), width - 80), top: Math.min(ys[hover] ?? padT + geo.innerH, padT + geo.innerH) }}>
          <div className="tt-muted">
            {labelFormat(h.label)}
            {unfinishedLast && hover === n - 1 ? " · so far" : ""}
          </div>
          <div className="tt-value">{format(h.value)}</div>
          {hp && (
            <div className="tt-row tt-muted">
              <span>Period before</span>
              <span>{format(hp.value)}</span>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function Sparkline({ values, tone = "muted", width = 84, height = 24 }: { values: (number | null)[]; tone?: "accent" | "money" | "muted"; width?: number; height?: number }) {
  const v = values.map((x) => x ?? 0);
  if (v.length < 2) return <svg width={width} height={height} aria-hidden="true" />;
  const max = Math.max(...v);
  const min = Math.min(...v);
  const span = max - min || 1;
  const xs = v.map((_, i) => (i / (v.length - 1)) * width);
  const ys = v.map((y) => height - 2 - ((y - min) / span) * (height - 4));
  const color = tone === "muted" ? "var(--muted)" : tone === "money" ? "var(--money)" : "var(--accent)";
  return (
    <svg width={width} height={height} aria-hidden="true" style={{ overflow: "visible" }}>
      <path d={path(xs, ys)} fill="none" stroke={color} strokeOpacity={tone === "muted" ? 0.6 : 1} strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  );
}

export interface ShareItem {
  key: string;
  label: ReactNode;
  value: number;
  display: string;
  title?: string;
}

/** Ranked list: name, value, share, and a slim 3 px share bar along each row's bottom. */
export function ShareList({ items, head, tone = "accent" }: { items: ShareItem[]; head?: [string, string]; tone?: "accent" | "money" }) {
  const total = items.reduce((s, i) => s + Math.max(0, i.value), 0);
  return (
    <div className="ranked">
      {head && (
        <div className="ranked-head">
          <span>{head[0]}</span>
          <span>{head[1]}</span>
        </div>
      )}
      {items.map((i) => {
        const share = total > 0 ? Math.max(0, i.value) / total : 0;
        const label = share > 0 && share < 0.001 ? "<0.1%" : `${(share * 100).toFixed(share < 0.1 ? 1 : 0)}%`;
        return (
          <div className="ranked-row" key={i.key} title={i.title}>
            <span className="grow truncate">{i.label}</span>
            <span className="val">{i.display}</span>
            <span className="share">{label}</span>
            <div className="share-track">
              <div className={`share-fill ${tone === "money" ? "money" : ""}`} style={{ width: `${share * 100}%` }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

/** Vertical pastel bars with a solid cap; the highest bar is lit. */
export function Bars({
  items,
  tone = "accent",
  format,
  height = 150,
}: {
  items: { key: string; label: string; value: number | null }[];
  tone?: "accent" | "money";
  format: (v: number | null) => string;
  height?: number;
}) {
  const max = Math.max(0, ...items.map((i) => i.value ?? 0));
  const top = items.reduce((best, i) => ((i.value ?? -1) > (best?.value ?? -1) ? i : best), items[0]);
  return (
    <div className="bars" style={{ gridTemplateColumns: `repeat(${items.length}, minmax(0, 1fr))`, height }}>
      {items.map((i) => (
        <div className="bar-col" key={i.key} title={`${i.label}: ${format(i.value)}`}>
          <div className="bar-track">
            <div
              className={`bar ${tone === "money" ? "money" : ""} ${i === top && max > 0 ? "lit" : ""}`}
              style={{ height: `${max > 0 ? Math.max(4, ((i.value ?? 0) / max) * 100) : 4}%` }}
            />
          </div>
          <span className="xsmall">{i.label}</span>
        </div>
      ))}
    </div>
  );
}
