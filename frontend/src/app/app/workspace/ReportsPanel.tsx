"use client";

import { ReactNode, useEffect, useMemo, useState } from "react";
import { AccountSync, api, ReportInfo } from "@/lib/api";
import { fmtDay, fmtRange } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconDownload, IconReports } from "@/components/icons";
import { Range } from "@/components/RangePicker";
import { Chip, Note } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";

const GROUPS: { title: string; names: string[] }[] = [
  { title: "Performance by day", names: ["campaign_daily", "ad_group_daily", "ad_daily", "keyword_daily", "search_term_daily"] },
  { title: "Breakdowns by day", names: ["device_daily", "country_daily", "hour_daily", "asset_group_daily", "product_daily"] },
  { title: "Older history", names: ["campaign_monthly"] },
  { title: "Current settings", names: ["campaigns", "ad_groups", "ads", "keywords", "conversion_actions", "asset_groups"] },
];

function coverage(report: ReportInfo, accounts: AccountSync[]): { text: string; ready: boolean } {
  if (report.kind === "entity") return { text: "Latest settings", ready: accounts.length > 0 };
  const covs = accounts.flatMap((a) => a.reports.filter((r) => r.report === report.name)).filter((r) => r.first_date);
  if (covs.length === 0) return { text: "Not imported yet", ready: false };
  const from = covs.map((c) => c.first_date!).sort()[0];
  const to = covs.map((c) => c.last_date!).sort().reverse()[0];
  return { text: `${fmtDay(from, true)} – ${fmtDay(to, true)}`, ready: true };
}

export function ReportsPanel({
  workspaceId,
  range,
  account,
  accounts,
  head,
}: {
  workspaceId: string;
  range: Range;
  account: string;
  accounts: AccountSync[];
  head: ReactNode;
}) {
  const [reports, setReports] = useState<ReportInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    setError(null);
    api
      .reports(workspaceId)
      .then(setReports)
      .catch((err) => setError(handleError(err, "Could not load reports.")));
  }, [workspaceId, retry]);

  const byName = useMemo(() => Object.fromEntries((reports ?? []).map((r) => [r.name, r])), [reports]);
  const accountName = accounts.find((a) => a.customer_id === account)?.name ?? account;

  return (
    <>
      {head}
      <div className="stack">
        <Note icon={<IconReports />} title={`CSV for ${fmtRange(range.start, range.end)}${account ? ` · ${accountName}` : ""}`}>
          Opens in Excel or Google Sheets. Money is in each account&apos;s currency; dates are the account&apos;s own reporting days.
        </Note>
        {error && (
          <ErrorState title="Could not load reports" message={error} onRetry={() => setRetry((n) => n + 1)} />
        )}
        {!reports && !error && (
          <LoadingState variant="list" rows={4} label="Loading reports" />
        )}
        {reports &&
          GROUPS.map((group) => {
            const items = group.names.map((n) => byName[n]).filter(Boolean);
            if (!items.length) return null;
            return (
              <section className="card" key={group.title} style={{ overflow: "hidden" }}>
                <div className="card-head" style={{ paddingBottom: 12 }}>
                  <h2>{group.title}</h2>
                  {group.title === "Older history" && <Chip>Monthly totals</Chip>}
                </div>
                <div className="report-grid">
                  {items.map((r) => {
                    const cov = coverage(r, accounts);
                    const href = api.exportUrl(workspaceId, r.name, r.kind === "entity" ? { account } : { start: range.start, end: range.end, account });
                    return (
                      <div className="report-item" key={r.name}>
                        <span className="icon-sq">
                          <IconReports />
                        </span>
                        <div className="grow">
                          <div className="truncate" style={{ fontWeight: 500 }}>
                            {r.title}
                          </div>
                          <div className="xsmall muted tabular">{cov.text}</div>
                        </div>
                        <a className="btn btn-secondary btn-sm" href={href} download aria-disabled={!cov.ready} title={`Download ${r.title} as CSV`}>
                          <IconDownload /> CSV
                        </a>
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}
      </div>
    </>
  );
}
