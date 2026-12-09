"use client";

import { useEffect, useState } from "react";
import {
  api,
  Change,
  DataQuality,
  Envelope,
  MetricRow,
  NotSignedIn,
  SummaryRow,
  SyncStatus,
} from "@/lib/api";
import { formatDate, formatDateTime, Pill, Tone } from "@/components/ui";

type Preset =
  | "yesterday"
  | "last7"
  | "last30"
  | "last90"
  | "last365"
  | "this_month"
  | "last_month";
const PRESETS: { value: Preset; label: string }[] = [
  { value: "yesterday", label: "Yesterday" },
  { value: "last7", label: "Last 7 days" },
  { value: "last30", label: "Last 30 days" },
  { value: "this_month", label: "This month" },
  { value: "last_month", label: "Last month" },
  { value: "last90", label: "Last 90 days" },
  { value: "last365", label: "Last 12 months" },
];

function iso(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function period(preset: Preset): { start: string; end: string } {
  const t = new Date();
  const day = (n: number) =>
    new Date(t.getFullYear(), t.getMonth(), t.getDate() - n);
  switch (preset) {
    case "yesterday":
      return { start: iso(day(1)), end: iso(day(1)) };
    case "last7":
      return { start: iso(day(7)), end: iso(day(1)) };
    case "last30":
      return { start: iso(day(30)), end: iso(day(1)) };
    case "last90":
      return { start: iso(day(90)), end: iso(day(1)) };
    case "last365":
      return { start: iso(day(365)), end: iso(day(1)) };
    case "this_month":
      return {
        start: iso(new Date(t.getFullYear(), t.getMonth(), 1)),
        end: iso(t),
      };
    case "last_month":
      return {
        start: iso(new Date(t.getFullYear(), t.getMonth() - 1, 1)),
        end: iso(new Date(t.getFullYear(), t.getMonth(), 0)),
      };
  }
}

const QUALITY: Record<DataQuality["status"], [string, Tone]> = {
  complete: ["Complete", "good"],
  partial: ["Partial", "busy"],
  outdated: ["Outdated", "warn"],
  pending: ["Still importing", "busy"],
  unavailable: ["No data", "bad"],
};

function money(v: unknown, currency: string | null): string {
  if (v === null || v === undefined) return "—";
  const n = Number(v);
  try {
    return n.toLocaleString(undefined, {
      style: "currency",
      currency: currency ?? "USD",
      maximumFractionDigits: 2,
    });
  } catch {
    return `${n.toFixed(2)} ${currency ?? ""}`;
  }
}
const num = (v: unknown, digits = 0) =>
  v === null || v === undefined
    ? "—"
    : Number(v).toLocaleString(undefined, { maximumFractionDigits: digits });
const pct = (v: unknown) =>
  v === null || v === undefined ? "—" : `${(Number(v) * 100).toFixed(2)}%`;
const times = (v: unknown) =>
  v === null || v === undefined ? "—" : `${Number(v).toFixed(2)}x`;

const TILES: {
  key: string;
  label: string;
  fmt: (v: unknown, c: string | null) => string;
  goodUp: boolean;
}[] = [
  { key: "cost", label: "Spend", fmt: money, goodUp: false },
  { key: "clicks", label: "Clicks", fmt: (v) => num(v), goodUp: true },
  {
    key: "conversions",
    label: "Conversions",
    fmt: (v) => num(v, 2),
    goodUp: true,
  },
  { key: "conversions_value", label: "Conv. value", fmt: money, goodUp: true },
  {
    key: "cost_per_conversion",
    label: "Cost / conv.",
    fmt: money,
    goodUp: false,
  },
  { key: "roas", label: "ROAS", fmt: (v) => times(v), goodUp: true },
  { key: "ctr", label: "CTR", fmt: (v) => pct(v), goodUp: true },
  { key: "avg_cpc", label: "Avg. CPC", fmt: money, goodUp: false },
];

function Delta({ c, goodUp }: { c: Change; goodUp: boolean }) {
  if (c.change_pct === null || c.change_pct === undefined) {
    return <span className="muted small">no earlier data</span>;
  }
  const up = Number(c.change_pct) > 0;
  const flat = Number(c.change_pct) === 0;
  const good = flat ? null : up === goodUp;
  return (
    <span
      className={`small ${good === null ? "muted" : good ? "delta-good" : "delta-bad"}`}
    >
      {up ? "▲" : flat ? "■" : "▼"} {Math.abs(Number(c.change_pct)).toFixed(1)}%
      vs previous
    </span>
  );
}

function Tiles({
  row,
  currency,
}: {
  row: Record<string, Change>;
  currency: string | null;
}) {
  return (
    <div className="tiles">
      {TILES.map((t) => (
        <div className="tile" key={t.key}>
          <span className="muted small">{t.label}</span>
          <strong>{t.fmt(row[t.key]?.current, currency)}</strong>
          {row[t.key] && <Delta c={row[t.key]} goodUp={t.goodUp} />}
        </div>
      ))}
    </div>
  );
}

export function PerformancePanel({ workspaceId }: { workspaceId: string }) {
  const [preset, setPreset] = useState<Preset>("last30");
  const [account, setAccount] = useState("");
  const [accounts, setAccounts] = useState<SyncStatus["accounts"]>([]);
  const [summary, setSummary] = useState<Envelope<
    SummaryRow,
    Record<string, Change>
  > | null>(null);
  const [campaigns, setCampaigns] = useState<Envelope<MetricRow> | null>(null);
  const [devices, setDevices] = useState<Envelope<MetricRow> | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .syncStatus(workspaceId)
      .then((s) => setAccounts(s.accounts))
      .catch(() => undefined);
  }, [workspaceId]);

  useEffect(() => {
    const p = { ...period(preset), account: account || undefined };
    setError(null);
    Promise.all([
      api.metrics<Envelope<SummaryRow, Record<string, Change>>>(
        workspaceId,
        "summary",
        p,
      ),
      api.metrics<Envelope<MetricRow>>(workspaceId, "rank/campaigns", {
        ...p,
        limit: "10",
      }),
      api.metrics<Envelope<MetricRow>>(workspaceId, "breakdown/device", p),
    ])
      .then(([s, c, d]) => {
        setSummary(s);
        setCampaigns(c);
        setDevices(d);
      })
      .catch((err) => {
        if (err instanceof NotSignedIn) {
          window.location.href = "/auth/login";
          return;
        }
        setError(
          err instanceof Error ? err.message : "Could not load performance.",
        );
      });
  }, [workspaceId, preset, account]);

  const q = summary?.data_quality;
  return (
    <>
      <section className="card">
        <div className="card-head">
          <div className="filters">
            <label className="field">
              Period
              <select
                value={preset}
                onChange={(e) => setPreset(e.target.value as Preset)}
              >
                {PRESETS.map((p) => (
                  <option key={p.value} value={p.value}>
                    {p.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              Account
              <select
                value={account}
                onChange={(e) => setAccount(e.target.value)}
              >
                <option value="">All selected accounts</option>
                {accounts.map((a) => (
                  <option key={a.customer_id} value={a.customer_id}>
                    {a.name ?? a.customer_id}
                  </option>
                ))}
              </select>
            </label>
          </div>
          {q && (
            <div style={{ textAlign: "right" }}>
              <Pill tone={QUALITY[q.status][1]}>
                Data: {QUALITY[q.status][0]}
              </Pill>
              <div className="muted small" style={{ marginTop: 4 }}>
                Synced {formatDateTime(q.last_synced_at)}
              </div>
            </div>
          )}
        </div>
        {summary && (
          <p className="muted small">
            {formatDate(summary.period.start)} to{" "}
            {formatDate(summary.period.end)}, compared with the same number of
            days before. Figures are Google-reported, in each account&apos;s
            currency and time zone.
          </p>
        )}
        {summary?.warnings.length ? (
          <div className="callout">
            {summary.warnings.map((w) => (
              <p key={w}>{w}</p>
            ))}
          </div>
        ) : null}
        {error && <p className="error">{error}</p>}
      </section>

      {summary && !summary.totals && summary.results.length === 0 && (
        <section className="card">
          <h2>No ad activity in this period</h2>
          <p className="muted">
            {summary.last_activity
              ? `The imported data shows no impressions or spend between ${formatDate(
                  summary.period.start,
                )} and ${formatDate(summary.period.end)}. The latest day with activity is ${formatDate(
                  summary.last_activity,
                )}. Pick a period that includes it, or wait for older history to finish importing.`
              : "No campaign activity has been imported for these accounts yet. If the import is still running, check the Data import card on the Overview tab; otherwise the accounts may have had no impressions or spend in the imported history."}
          </p>
        </section>
      )}

      {summary &&
        (summary.totals ? (
          <section className="card">
            <h2>Totals</h2>
            <Tiles row={summary.totals} currency={summary.currency} />
          </section>
        ) : (
          summary.results.map((r) => (
            <section className="card" key={r.account}>
              <h2>
                {r.account_name ?? r.account}{" "}
                <span className="muted small">{r.currency}</span>
              </h2>
              <Tiles
                row={r as unknown as Record<string, Change>}
                currency={r.currency}
              />
            </section>
          ))
        ))}

      {campaigns && campaigns.results.length > 0 && (
        <section className="card">
          <h2>Top campaigns by spend</h2>
          <div className="table-wrap">
            <table className="data">
              <thead>
                <tr>
                  <th>Campaign</th>
                  <th>Type</th>
                  <th className="num">Spend</th>
                  <th className="num">Clicks</th>
                  <th className="num">Conv.</th>
                  <th className="num">Cost / conv.</th>
                  <th className="num">ROAS</th>
                </tr>
              </thead>
              <tbody>
                {campaigns.results.map((c) => (
                  <tr key={`${c.account}-${c.campaign_id}`}>
                    <td>{c.campaign ?? c.campaign_id}</td>
                    <td className="muted">
                      {String(c.channel ?? "")
                        .replaceAll("_", " ")
                        .toLowerCase()}
                    </td>
                    <td className="num">{money(c.cost, c.currency)}</td>
                    <td className="num">{num(c.clicks)}</td>
                    <td className="num">{num(c.conversions, 2)}</td>
                    <td className="num">
                      {money(c.cost_per_conversion, c.currency)}
                    </td>
                    <td className="num">{times(c.roas)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {devices && devices.results.length > 0 && (
        <section className="card">
          <h2>By device</h2>
          <table className="data">
            <thead>
              <tr>
                <th>Device</th>
                <th className="num">Spend</th>
                <th className="num">Clicks</th>
                <th className="num">Conv. rate</th>
                <th className="num">Cost / conv.</th>
              </tr>
            </thead>
            <tbody>
              {devices.results.map((d) => (
                <tr key={`${d.account}-${d.segment}`}>
                  <td>{String(d.segment).toLowerCase()}</td>
                  <td className="num">{money(d.cost, d.currency)}</td>
                  <td className="num">{num(d.clicks)}</td>
                  <td className="num">{pct(d.conversion_rate)}</td>
                  <td className="num">
                    {money(d.cost_per_conversion, d.currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
