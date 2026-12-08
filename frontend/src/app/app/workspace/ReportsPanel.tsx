"use client";

import { useEffect, useMemo, useState } from "react";
import { AccountSync, api, ReportInfo, SyncStatus } from "@/lib/api";
import { formatDate } from "@/components/ui";

type Preset = "last7" | "last30" | "last90" | "this_month" | "last_month" | "all" | "custom";

const PRESETS: { value: Preset; label: string }[] = [
  { value: "last7", label: "Last 7 days" },
  { value: "last30", label: "Last 30 days" },
  { value: "last90", label: "Last 90 days" },
  { value: "this_month", label: "This month" },
  { value: "last_month", label: "Last month" },
  { value: "all", label: "All imported data" },
  { value: "custom", label: "Custom range" },
];

function iso(d: Date): string {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function range(preset: Preset): { start: string; end: string } {
  const today = new Date();
  const daysAgo = (n: number) => new Date(today.getFullYear(), today.getMonth(), today.getDate() - n);
  switch (preset) {
    case "last7":
      return { start: iso(daysAgo(6)), end: iso(today) };
    case "last30":
      return { start: iso(daysAgo(29)), end: iso(today) };
    case "last90":
      return { start: iso(daysAgo(89)), end: iso(today) };
    case "this_month":
      return { start: iso(new Date(today.getFullYear(), today.getMonth(), 1)), end: iso(today) };
    case "last_month":
      return {
        start: iso(new Date(today.getFullYear(), today.getMonth() - 1, 1)),
        end: iso(new Date(today.getFullYear(), today.getMonth(), 0)),
      };
    default:
      return { start: "", end: "" };
  }
}

const GROUPS: { title: string; names: string[] }[] = [
  {
    title: "Performance",
    names: ["campaign_daily", "ad_group_daily", "ad_daily", "keyword_daily", "search_term_daily"],
  },
  {
    title: "Breakdowns",
    names: ["device_daily", "country_daily", "hour_daily", "asset_group_daily", "product_daily"],
  },
  { title: "Older history", names: ["campaign_monthly"] },
  {
    title: "Settings (current state)",
    names: ["campaigns", "ad_groups", "ads", "keywords", "conversion_actions", "asset_groups"],
  },
];

function coverageText(report: ReportInfo, accounts: AccountSync[]): string {
  if (report.kind === "entity") return "Current settings, no dates";
  const covs = accounts
    .flatMap((a) => a.reports.filter((r) => r.report === report.name))
    .filter((r) => r.first_date);
  if (covs.length === 0) return "Not imported yet";
  const from = covs.map((c) => c.first_date!).sort()[0];
  const to = covs.map((c) => c.last_date!).sort().reverse()[0];
  return `${formatDate(from)} to ${formatDate(to)}`;
}

export function ReportsPanel({ workspaceId }: { workspaceId: string }) {
  const [reports, setReports] = useState<ReportInfo[]>([]);
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [preset, setPreset] = useState<Preset>("last30");
  const [custom, setCustom] = useState(range("last30"));
  const [account, setAccount] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.reports(workspaceId), api.syncStatus(workspaceId)])
      .then(([r, s]) => {
        setReports(r);
        setStatus(s);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load reports."));
  }, [workspaceId]);

  const dates = preset === "custom" ? custom : range(preset);
  const byName = useMemo(() => Object.fromEntries(reports.map((r) => [r.name, r])), [reports]);
  const accounts = status?.accounts ?? [];

  return (
    <>
      <section className="card">
        <h2>Export reports</h2>
        <p className="muted small">
          Downloads a CSV file you can open in Excel or Google Sheets. Money is in each
          account&apos;s currency; dates are the account&apos;s own reporting dates. Conversions are as
          reported by Google.
        </p>
        <div className="filters">
          <label className="field">
            Period
            <select value={preset} onChange={(e) => setPreset(e.target.value as Preset)}>
              {PRESETS.map((p) => (
                <option key={p.value} value={p.value}>
                  {p.label}
                </option>
              ))}
            </select>
          </label>
          {preset === "custom" && (
            <>
              <label className="field">
                From
                <input
                  type="date"
                  value={custom.start}
                  onChange={(e) => setCustom({ ...custom, start: e.target.value })}
                />
              </label>
              <label className="field">
                To
                <input
                  type="date"
                  value={custom.end}
                  onChange={(e) => setCustom({ ...custom, end: e.target.value })}
                />
              </label>
            </>
          )}
          <label className="field">
            Account
            <select value={account} onChange={(e) => setAccount(e.target.value)}>
              <option value="">All selected accounts</option>
              {accounts.map((a) => (
                <option key={a.customer_id} value={a.customer_id}>
                  {a.name ?? a.customer_id}
                </option>
              ))}
            </select>
          </label>
        </div>
        {accounts.length === 0 && status && (
          <p className="muted">No data yet: connect Google Ads and pick accounts on the Overview tab.</p>
        )}
        {error && <p className="error">{error}</p>}
      </section>

      {GROUPS.map((group) => (
        <section className="card" key={group.title}>
          <h3 style={{ marginTop: 0 }}>{group.title}</h3>
          <div className="report-grid">
            {group.names
              .map((n) => byName[n])
              .filter(Boolean)
              .map((r) => (
                <div className="report" key={r.name}>
                  <div>
                    <strong>{r.title}</strong>
                    <span className="muted small">{coverageText(r, accounts)}</span>
                  </div>
                  <a
                    className="button secondary small"
                    href={api.exportUrl(
                      workspaceId,
                      r.name,
                      r.kind === "entity"
                        ? { account }
                        : { start: dates.start, end: dates.end, account },
                    )}
                    download
                  >
                    CSV
                  </a>
                </div>
              ))}
          </div>
        </section>
      ))}
    </>
  );
}
