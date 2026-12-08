"use client";

import { Suspense, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "next/navigation";
import {
  AccountChoice,
  AdAccount,
  api,
  GoogleAdsConnection,
  NotSignedIn,
  Workspace,
} from "@/lib/api";

const RETURN_MESSAGES: Record<string, { text: string; error: boolean }> = {
  connected: { text: "Google Ads is connected. Choose the accounts to import below.", error: false },
  cancelled: { text: "Google sign-in was cancelled. Nothing was changed.", error: true },
  scope: {
    text: "Google Ads access was not granted. Connect again and tick the Google Ads permission.",
    error: true,
  },
  forbidden: { text: "Only owners and admins can connect Google Ads.", error: true },
  failed: { text: "Google did not complete the connection. Please try again.", error: true },
};

const STATUS_TEXT: Record<GoogleAdsConnection["status"], string> = {
  not_connected: "Not connected",
  connected: "Connected",
  needs_reconnect: "Reconnect needed",
  error: "Needs attention",
  disconnected: "Disconnected",
};

function historyOptions(conn: GoogleAdsConnection): { value: number; label: string }[] {
  const daily = [3, 6, 12, 24, conn.max_daily_history_months].map((m) => ({
    value: m,
    label: `${m} months, daily${m === conn.default_history_months ? " (default)" : ""}`,
  }));
  return [
    ...daily,
    {
      value: conn.max_history_months,
      label: `${conn.max_history_months / 12} years (older than ${conn.max_daily_history_months} months as monthly totals)`,
    },
  ];
}

function accountLabel(a: AdAccount): string {
  return a.name ? `${a.name} (${a.customer_id})` : a.customer_id;
}

function AccountRow({
  account,
  choice,
  options,
  disabled,
  onChange,
}: {
  account: AdAccount;
  choice: AccountChoice;
  options: { value: number; label: string }[];
  disabled: boolean;
  onChange: (c: AccountChoice) => void;
}) {
  const note = [
    account.is_manager ? "manager account" : null,
    account.is_test_account ? "test account" : null,
    account.google_status && account.google_status !== "ENABLED"
      ? account.google_status.toLowerCase()
      : null,
    !account.accessible ? "no longer accessible" : null,
    [account.currency_code, account.time_zone].filter(Boolean).join(", ") || null,
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="account" style={{ paddingLeft: `${account.level * 20}px` }}>
      <label className="account-main">
        <input
          type="checkbox"
          checked={choice.selected}
          disabled={disabled || !account.selectable}
          onChange={(e) => onChange({ ...choice, selected: e.target.checked })}
        />
        <span>
          <strong>{accountLabel(account)}</strong>
          <br />
          <span className="muted small">{note}</span>
        </span>
      </label>
      {account.selectable && (
        <select
          value={choice.history_months}
          disabled={disabled || !choice.selected}
          onChange={(e) => onChange({ ...choice, history_months: Number(e.target.value) })}
          aria-label={`History to import for ${accountLabel(account)}`}
        >
          {options.some((o) => o.value === choice.history_months) ? null : (
            <option value={choice.history_months}>{choice.history_months} months</option>
          )}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      )}
    </li>
  );
}

function GoogleAdsCard({ workspaceId }: { workspaceId: string }) {
  const [conn, setConn] = useState<GoogleAdsConnection | null>(null);
  const [choices, setChoices] = useState<Record<string, AccountChoice>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const apply = useCallback((c: GoogleAdsConnection) => {
    setConn(c);
    setChoices(
      Object.fromEntries(
        c.accounts.map((a) => [
          a.customer_id,
          { customer_id: a.customer_id, selected: a.selected, history_months: a.history_months },
        ]),
      ),
    );
  }, []);

  const run = useCallback(
    async (fn: () => Promise<GoogleAdsConnection>, after?: () => void) => {
      setBusy(true);
      setError(null);
      setSaved(false);
      try {
        apply(await fn());
        after?.();
      } catch (err) {
        if (err instanceof NotSignedIn) {
          window.location.href = "/auth/login";
          return;
        }
        setError(err instanceof Error ? err.message : "Something went wrong.");
      } finally {
        setBusy(false);
      }
    },
    [apply],
  );

  useEffect(() => {
    void run(() => api.googleAds(workspaceId));
  }, [run, workspaceId]);

  const options = useMemo(() => (conn ? historyOptions(conn) : []), [conn]);
  const dirty = useMemo(
    () =>
      conn?.accounts.some((a) => {
        const c = choices[a.customer_id];
        return c && (c.selected !== a.selected || c.history_months !== a.history_months);
      }) ?? false,
    [conn, choices],
  );

  if (!conn) {
    return (
      <section className="card">
        <h2>Google Ads</h2>
        {error ? <p className="error">{error}</p> : <p className="muted">Loading…</p>}
      </section>
    );
  }

  const connected = conn.status === "connected" || conn.status === "error";
  const selectedCount = Object.values(choices).filter((c) => c.selected).length;
  const connectLabel =
    conn.status === "not_connected" || conn.status === "disconnected"
      ? "Connect Google account"
      : "Reconnect Google account";

  return (
    <section className="card">
      <h2>
        Google Ads <span className="tag">{STATUS_TEXT[conn.status]}</span>
      </h2>
      {conn.google_email && conn.status !== "disconnected" && (
        <p className="muted">Connected as {conn.google_email}.</p>
      )}
      {conn.last_error && <p className="error">{conn.last_error}</p>}
      {conn.status === "not_connected" && (
        <p className="muted">
          Sign in with the Google account that has access to your Google Ads accounts. If you
          use a manager (MCC) account, its client accounts are listed too.
        </p>
      )}
      {!conn.configured && (
        <div className="error">
          <p>
            Connecting is switched off because the server is missing:{" "}
            <strong>{conn.missing_settings.join(", ")}</strong>.
          </p>
          <p className="small">
            Add {conn.missing_settings.length === 1 ? "it" : "them"} to the <code>.env</code> file
            next to <code>docker-compose.yml</code> (not <code>.env.example</code>), save, then
            run <code>docker compose up -d --force-recreate app</code> and reload this page.
            Containers only read <code>.env</code> when they are created.
          </p>
        </div>
      )}

      {conn.can_manage && (
        <div className="actions">
          {conn.status !== "connected" &&
            (conn.configured ? (
              <a className="button" href={api.googleAdsConnectUrl(workspaceId)}>
                {connectLabel}
              </a>
            ) : (
              <button className="button" disabled title="Server setup is incomplete">
                {connectLabel}
              </button>
            ))}
          {connected && conn.configured && (
            <button
              className="button secondary"
              disabled={busy}
              onClick={() => run(() => api.refreshGoogleAds(workspaceId))}
            >
              Refresh account list
            </button>
          )}
          {conn.status !== "not_connected" && conn.status !== "disconnected" && (
            <button
              className="button danger"
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    "Disconnect Google Ads? We revoke our access at Google and stop importing.",
                  )
                ) {
                  void run(() => api.disconnectGoogleAds(workspaceId));
                }
              }}
            >
              Disconnect
            </button>
          )}
        </div>
      )}

      {conn.accounts.length > 0 && conn.status !== "disconnected" && (
        <>
          <h3>Accounts</h3>
          <p className="muted small">
            Tick the ad accounts to import. Google keeps daily data for {conn.max_daily_history_months}{" "}
            months; older periods are available as monthly totals only.
          </p>
          <ul className="list">
            {conn.accounts.map((a) => (
              <AccountRow
                key={a.customer_id}
                account={a}
                choice={choices[a.customer_id]}
                options={options}
                disabled={busy || !conn.can_manage}
                onChange={(c) => {
                  setSaved(false);
                  setChoices((prev) => ({ ...prev, [c.customer_id]: c }));
                }}
              />
            ))}
          </ul>
          {conn.can_manage && (
            <div className="actions">
              <button
                className="button"
                disabled={busy || !dirty}
                onClick={() =>
                  run(
                    () => api.saveGoogleAdsAccounts(workspaceId, Object.values(choices)),
                    () => setSaved(true),
                  )
                }
              >
                Save selection
              </button>
              <span className="muted small">
                {saved ? "Saved. " : ""}
                {selectedCount} account{selectedCount === 1 ? "" : "s"} selected.
              </span>
            </div>
          )}
        </>
      )}
      {connected && conn.accounts.length === 0 && !conn.last_error && (
        <p className="muted">
          This Google user has no Google Ads accounts. Connect with another Google account.
        </p>
      )}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

function WorkspacePage() {
  const params = useSearchParams();
  const id = params.get("id");
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [error, setError] = useState<string | null>(null);
  const returned = params.get("google_ads_error") ?? params.get("google_ads");
  const message = returned ? RETURN_MESSAGES[returned] : undefined;

  useEffect(() => {
    if (!id) return;
    api
      .workspace(id)
      .then(setWorkspace)
      .catch((err) => {
        if (err instanceof NotSignedIn) {
          window.location.href = "/auth/login";
          return;
        }
        setError(err instanceof Error ? err.message : "Could not load the workspace.");
      });
  }, [id]);

  if (!id) return <main><p className="error">No workspace selected.</p></main>;
  if (error) return <main><p className="error">{error}</p></main>;
  if (!workspace) return <main><p className="muted">Loading…</p></main>;

  return (
    <main>
      <header className="bar">
        <div>
          <a className="link" href="/app/">
            ← Your businesses
          </a>
          <h1>{workspace.name}</h1>
        </div>
        <a className="link" href="/auth/logout">
          Sign out
        </a>
      </header>
      {message && <p className={message.error ? "error banner" : "notice banner"}>{message.text}</p>}
      <GoogleAdsCard workspaceId={workspace.id} />
    </main>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<main><p className="muted">Loading…</p></main>}>
      <WorkspacePage />
    </Suspense>
  );
}
