"use client";

import { useCallback, useEffect, useState } from "react";
import { AccountSync, api, NotSignedIn, SyncState, SyncStatus } from "@/lib/api";
import { formatDate, formatDateTime, Pill, Progress, Tone } from "@/components/ui";

const STATE: Record<SyncState, [string, Tone]> = {
  waiting: ["Waiting to start", "neutral"],
  importing: ["Importing", "busy"],
  up_to_date: ["Up to date", "good"],
  attention: ["Needs attention", "warn"],
};

function historyLabel(months: number): string {
  if (months > 37) return `${months / 12} years (monthly before 37 months)`;
  return `${months} months, daily`;
}

function AccountStatus({ a }: { a: AccountSync }) {
  const [label, tone] = STATE[a.state];
  const busy = a.queued + a.running;
  return (
    <div className="sync-row">
      <div className="sync-row-head">
        <div>
          <strong>{a.name ?? a.customer_id}</strong>{" "}
          <span className="muted small">{a.customer_id}</span>
        </div>
        <Pill tone={tone}>{label}</Pill>
      </div>
      <Progress value={a.progress} />
      <dl className="sync-meta">
        <div>
          <dt>Daily data</dt>
          <dd>
            {a.data_from ? `${formatDate(a.data_from)} to ${formatDate(a.data_to)}` : "Not yet"}
          </dd>
        </div>
        <div>
          <dt>History requested</dt>
          <dd>
            {historyLabel(a.history_months)} (from {formatDate(a.target_from)})
          </dd>
        </div>
        <div>
          <dt>Last synced</dt>
          <dd>{formatDateTime(a.last_synced_at)}</dd>
        </div>
        <div>
          <dt>Jobs</dt>
          <dd>
            {busy ? `${busy} to go` : "None waiting"}
            {a.failed ? `, ${a.failed} failed` : ""}
          </dd>
        </div>
      </dl>
      {a.errors.length > 0 && (
        <div className="callout">
          {a.errors.map((e) => (
            <p key={e}>{e}</p>
          ))}
        </div>
      )}
      <details>
        <summary>Coverage by report</summary>
        <table className="data">
          <thead>
            <tr>
              <th>Report</th>
              <th>From</th>
              <th>To</th>
              <th>Synced</th>
            </tr>
          </thead>
          <tbody>
            {a.reports.map((r) => (
              <tr key={r.report}>
                <td>{r.title}</td>
                <td>{formatDate(r.first_date)}</td>
                <td>{formatDate(r.last_date)}</td>
                <td>{formatDateTime(r.last_synced_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

export function SyncCard({ workspaceId, refreshKey }: { workspaceId: string; refreshKey: number }) {
  const [status, setStatus] = useState<SyncStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(
    async (fn: () => Promise<SyncStatus>) => {
      try {
        setStatus(await fn());
        setError(null);
      } catch (err) {
        if (err instanceof NotSignedIn) {
          window.location.href = "/auth/login";
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load sync status.");
      }
    },
    [],
  );

  useEffect(() => {
    void load(() => api.syncStatus(workspaceId));
  }, [load, workspaceId, refreshKey]);

  const active = status?.accounts.some((a) => a.queued + a.running > 0) ?? false;
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void load(() => api.syncStatus(workspaceId)), 5000);
    return () => clearInterval(timer);
  }, [active, load, workspaceId]);

  if (!status) {
    return (
      <section className="card">
        <h2>Data import</h2>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}
      </section>
    );
  }

  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2>Data import</h2>
          <p className="muted small" style={{ margin: 0 }}>
            Campaign totals refresh every 6 hours. Everything else refreshes once a day (last
            30 days) and once a week (last 90 days), because Google keeps updating conversions
            after the click.
          </p>
        </div>
        {status.can_manage && status.accounts.length > 0 && (
          <button
            className="button secondary small"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              await load(() => api.syncNow(workspaceId));
              setBusy(false);
            }}
          >
            Sync now
          </button>
        )}
      </div>
      {status.accounts.length === 0 ? (
        <p className="muted">No accounts selected yet. Pick accounts above to start importing.</p>
      ) : (
        status.accounts.map((a) => <AccountStatus key={a.customer_id} a={a} />)
      )}
      <p className="muted small">
        Google Ads API use today: {status.operations_today.toLocaleString()} of{" "}
        {status.operation_limit.toLocaleString()} operations.
        {active ? " Updating live…" : ""}
      </p>
      {error && <p className="error">{error}</p>}
    </section>
  );
}
