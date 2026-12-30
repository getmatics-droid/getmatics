"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { addDays, daysBetween, fmtRange, iso, parseDay } from "@/lib/format";
import { IconCalendar, IconCheck, IconChevronDown, IconChevronLeft, IconChevronRight } from "./icons";
import { Popover } from "./Popover";
import { firstFreeDay, FREE_DAYS, usePlan } from "@/lib/plan";

export type Preset =
  | "yesterday"
  | "last7"
  | "last30"
  | "last90"
  | "last365"
  | "this_month"
  | "last_month"
  | "custom";

export interface Range {
  preset: Preset;
  start: string;
  end: string;
}

const GROUPS: { value: Preset; label: string }[][] = [
  [
    { value: "last7", label: "Last 7 days" },
    { value: "last30", label: "Last 30 days" },
    { value: "last90", label: "Last 90 days" },
    { value: "last365", label: "Last 12 months" },
  ],
  [
    { value: "yesterday", label: "Yesterday" },
    { value: "this_month", label: "This month" },
    { value: "last_month", label: "Last month" },
  ],
];

export const PRESET_LABEL: Record<Preset, string> = {
  yesterday: "Yesterday",
  last7: "Last 7 days",
  last30: "Last 30 days",
  last90: "Last 90 days",
  last365: "Last 12 months",
  this_month: "This month",
  last_month: "Last month",
  custom: "Custom",
};

/** Complete days end yesterday; "This month" runs to today and is marked unfinished. */
export function presetRange(preset: Preset, now = new Date()): Range {
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const y = addDays(today, -1);
  const back = (n: number) => ({ start: iso(addDays(y, -(n - 1))), end: iso(y) });
  switch (preset) {
    case "yesterday":
      return { preset, start: iso(y), end: iso(y) };
    case "last7":
      return { preset, ...back(7) };
    case "last90":
      return { preset, ...back(90) };
    case "last365":
      return { preset, ...back(365) };
    case "this_month":
      return { preset, start: iso(new Date(today.getFullYear(), today.getMonth(), 1)), end: iso(today) };
    case "last_month":
      return {
        preset,
        start: iso(new Date(today.getFullYear(), today.getMonth() - 1, 1)),
        end: iso(new Date(today.getFullYear(), today.getMonth(), 0)),
      };
    case "last30":
    default:
      return { preset: "last30", ...back(30) };
  }
}

export function rangeLabel(r: Range): string {
  return r.preset === "custom" ? fmtRange(r.start, r.end) : PRESET_LABEL[r.preset];
}

function Calendar({
  initial,
  first: firstDay,
  onApply,
  onBack,
}: {
  initial: Range;
  /** The earliest day that can be picked. */
  first: string | null;
  onApply: (r: Range) => void;
  onBack: () => void;
}) {
  const today = useMemo(() => {
    const n = new Date();
    return iso(new Date(n.getFullYear(), n.getMonth(), n.getDate()));
  }, []);
  const [month, setMonth] = useState(() => {
    const d = parseDay(initial.end);
    return new Date(d.getFullYear(), d.getMonth(), 1);
  });
  const [start, setStart] = useState<string | null>(initial.start);
  const [end, setEnd] = useState<string | null>(initial.end);
  const [hover, setHover] = useState<string | null>(null);

  // Monday-first, six fixed rows so the popover never jumps in height.
  const first = new Date(month.getFullYear(), month.getMonth(), 1);
  const offset = (first.getDay() + 6) % 7;
  const cells = Array.from({ length: 42 }, (_, i) => addDays(first, i - offset));
  const weekdays = Array.from({ length: 7 }, (_, i) =>
    addDays(new Date(2024, 0, 1), i).toLocaleDateString(undefined, { weekday: "narrow" }),
  );

  const lo = start;
  const hi = end ?? (start && hover && hover >= start ? hover : null);

  function pick(day: string) {
    if (!start || end) {
      setStart(day);
      setEnd(null);
    } else if (day < start) {
      setStart(day);
    } else {
      setEnd(day);
    }
  }

  return (
    <div className="cal">
      <button className="btn btn-ghost btn-sm" onClick={onBack} style={{ marginBottom: 6 }}>
        <IconChevronLeft /> Ranges
      </button>
      <div className="cal-head">
        <button
          className="btn btn-ghost btn-sm icon-btn"
          aria-label="Previous month"
          onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() - 1, 1))}
        >
          <IconChevronLeft />
        </button>
        <span>{month.toLocaleDateString(undefined, { month: "long", year: "numeric" })}</span>
        <button
          className="btn btn-ghost btn-sm icon-btn"
          aria-label="Next month"
          disabled={iso(new Date(month.getFullYear(), month.getMonth() + 1, 1)) > today}
          onClick={() => setMonth(new Date(month.getFullYear(), month.getMonth() + 1, 1))}
        >
          <IconChevronRight />
        </button>
      </div>
      <div className="cal-grid" onMouseLeave={() => setHover(null)}>
        {weekdays.map((w, i) => (
          <div className="cal-wd" key={i}>
            {w}
          </div>
        ))}
        {cells.map((d) => {
          const day = iso(d);
          const cls = [
            "cal-day",
            d.getMonth() !== month.getMonth() ? "out" : "",
            lo && hi && day >= lo && day <= hi ? "in-range" : "",
            day === lo ? "start" : "",
            day === hi || (day === lo && !hi) ? "end" : "",
            day === today ? "today" : "",
          ].join(" ");
          return (
            <button
              key={day}
              className={cls}
              disabled={day > today || (firstDay !== null && day < firstDay)}
              onClick={() => pick(day)}
              onMouseEnter={() => setHover(day)}
              aria-label={d.toDateString()}
            >
              <span>{d.getDate()}</span>
            </button>
          );
        })}
      </div>
      <div className="cal-foot">
        <span className="small muted tabular">
          {start && end ? `${fmtRange(start, end)} · ${daysBetween(start, end)} days` : "Pick the last day"}
        </span>
        <button
          className="btn btn-primary btn-sm"
          disabled={!start || !end}
          onClick={() => start && end && onApply({ preset: "custom", start, end })}
        >
          Apply
        </button>
      </div>
    </div>
  );
}

export function RangePicker({ value, onChange }: { value: Range; onChange: (r: Range) => void }) {
  const [custom, setCustom] = useState(false);
  const { plan, billing } = usePlan();
  const firstDay = plan.full ? null : firstFreeDay();
  const locked = (p: Preset) => firstDay !== null && presetRange(p).start < firstDay;
  return (
    <Popover
      trigger={(open, toggle) => (
        <button
          className="pill-btn"
          aria-expanded={open}
          onClick={() => {
            setCustom(false);
            toggle();
          }}
          title={fmtRange(value.start, value.end)}
        >
          <IconCalendar />
          <span className="truncate">{rangeLabel(value)}</span>
          <IconChevronDown />
        </button>
      )}
    >
      {(close) =>
        custom ? (
          <Calendar
            initial={value}
            first={firstDay}
            onBack={() => setCustom(false)}
            onApply={(r) => {
              onChange(r);
              close();
            }}
          />
        ) : (
          <div style={{ minWidth: 230 }}>
            {GROUPS.map((g, gi) => (
              <div key={gi}>
                {gi > 0 && <div className="menu-sep" />}
                {g.map((p) => (
                  <button
                    key={p.value}
                    className="menu-item"
                    role="menuitemradio"
                    aria-checked={value.preset === p.value}
                    disabled={locked(p.value)}
                    onClick={() => {
                      onChange(presetRange(p.value));
                      close();
                    }}
                  >
                    {p.label}
                    {value.preset === p.value && <IconCheck className="check" />}
                    {locked(p.value) && <span className="pro-chip">Pro</span>}
                  </button>
                ))}
              </div>
            ))}
            <div className="menu-sep" />
            <button className="menu-item" onClick={() => setCustom(true)}>
              Custom range…
              {value.preset === "custom" ? (
                <IconCheck className="check" />
              ) : (
                <IconChevronRight className="check" style={{ color: "var(--muted)" }} />
              )}
            </button>
            {firstDay && (
              <p className="menu-note xsmall muted">
                Free shows the last {FREE_DAYS} days. <Link href={billing}>See Pro</Link>
              </p>
            )}
          </div>
        )
      }
    </Popover>
  );
}
