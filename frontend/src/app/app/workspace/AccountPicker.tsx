"use client";

import { useMemo, useState } from "react";
import { AccountChoice, AdAccount, AdPlatform, api, GoogleAdsConnection } from "@/lib/api";
import { historyLabel } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconArrowRight, IconRefresh } from "@/components/icons";
import { Chip } from "@/components/ui";

interface HistoryOption {
  months: number;
  title: string;
  sub: string;
}

function historyOptions(conn: GoogleAdsConnection): HistoryOption[] {
  const d = conn.max_daily_history_months;
  const all = [
    { months: 3, title: "3 months", sub: "Fastest" },
    { months: 6, title: "6 months", sub: "Recommended" },
    { months: 12, title: "1 year", sub: "Daily" },
    { months: 24, title: "2 years", sub: "Daily" },
    { months: d, title: `${d} months`, sub: "Most daily data" },
    { months: conn.max_history_months, title: historyLabel(conn.max_history_months, d), sub: `Monthly before ${d} mo.` },
  ];
  const seen = new Set<number>();
  return all
    .filter((o) => o.months <= conn.max_history_months && !seen.has(o.months) && seen.add(o.months))
    .map((o) => (o.months === conn.default_history_months ? { ...o, sub: "Recommended" } : o.sub === "Recommended" ? { ...o, sub: "Daily" } : o));
}

function AccountLine({
  account,
  choice,
  options,
  disabled,
  onChange,
}: {
  account: AdAccount;
  choice: AccountChoice;
  options: HistoryOption[];
  disabled: boolean;
  onChange: (c: AccountChoice) => void;
}) {
  const chips = [
    account.is_manager && "Manager",
    account.is_test_account && "Test account",
    account.google_status && !["ENABLED", "ACTIVE"].includes(account.google_status) && account.google_status.toLowerCase().replace(/_/g, " "),
    !account.accessible && "No access",
    account.other_selected && `In ${account.other_workspace_name ?? "another workspace"}`,
    !account.other_selected && account.other_workspace_id && `Was in ${account.other_workspace_name ?? "another workspace"}`,
  ].filter(Boolean) as string[];
  const movesIn = choice.selected && !account.selected && !!account.other_workspace_id;
  const facts = [account.customer_id, account.currency_code, account.time_zone, account.business_name && `via ${account.business_name}`].filter(Boolean).join(" · ");
  const selectable = account.selectable;
  return (
    <div className={`acct ${account.is_manager ? "manager" : ""}`} style={{ paddingLeft: 16 + account.level * 24 }}>
      <label style={{ cursor: selectable ? "pointer" : "default" }}>
        {selectable ? (
          <input
            type="checkbox"
            className="checkbox"
            checked={choice.selected}
            disabled={disabled}
            onChange={(e) => onChange({ ...choice, selected: e.target.checked })}
          />
        ) : (
          <span style={{ width: 18 }} />
        )}
        <span className="grow">
          <span className="truncate" style={{ display: "block", fontWeight: 500 }}>
            {account.name ?? account.customer_id}
          </span>
          <span className="meta">
            <span className="xsmall muted tabular">{facts}</span>
            {chips.map((c) => (
              <Chip key={c}>{c}</Chip>
            ))}
          </span>
          {movesIn && (
            <span className="xsmall" style={{ display: "block", color: "var(--warn-ink)", marginTop: 2 }}>
              Moves here from {account.other_workspace_name ?? "the other workspace"}, with its imported history. It stops showing there.
            </span>
          )}
        </span>
      </label>
      {selectable && choice.selected && (
        <select
          value={choice.history_months}
          disabled={disabled}
          onChange={(e) => onChange({ ...choice, history_months: Number(e.target.value) })}
          aria-label={`History for ${account.name ?? account.customer_id}`}
        >
          {!options.some((o) => o.months === choice.history_months) && (
            <option value={choice.history_months}>{historyLabel(choice.history_months)}</option>
          )}
          {options.map((o) => (
            <option key={o.months} value={o.months}>
              {o.title}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

export function AccountPicker({
  workspaceId,
  conn,
  mode,
  onSaved,
  onCancel,
}: {
  workspaceId: string;
  conn: GoogleAdsConnection;
  mode: "onboarding" | "manage";
  onSaved: (c: GoogleAdsConnection) => void;
  onCancel?: () => void;
}) {
  const platform: AdPlatform = conn.platform ?? "google_ads";
  const source = platform === "meta_ads" ? "Meta" : "Google";
  const options = useMemo(() => historyOptions(conn), [conn]);
  const firstRun = !conn.accounts.some((a) => a.selected);
  const [choices, setChoices] = useState<Record<string, AccountChoice>>(() =>
    Object.fromEntries(
      conn.accounts.map((a) => [
        a.customer_id,
        {
          customer_id: a.customer_id,
          // First run: tick every account that can be imported, so the common case is one click.
          // Accounts that belong to another workspace are never ticked for you.
          selected: firstRun ? a.selectable && !a.is_test_account && !a.other_workspace_id : a.selected,
          history_months: a.history_months || conn.default_history_months,
        },
      ]),
    ),
  );
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const selected = Object.values(choices).filter((c) => c.selected);
  const months = new Set(selected.map((c) => c.history_months));
  const common = months.size === 1 ? [...months][0] : null;
  const selectable = conn.accounts.filter((a) => a.selectable);
  const free = selectable.filter((a) => a.selected || !a.other_workspace_id);
  const allOn = free.length > 0 && free.every((a) => choices[a.customer_id]?.selected);

  function setAll(patch: Partial<AccountChoice>, onlySelected = false) {
    setChoices((prev) =>
      Object.fromEntries(
        Object.entries(prev).map(([id, c]) => {
          const a = conn.accounts.find((x) => x.customer_id === id);
          if (!a?.selectable || (onlySelected && !c.selected)) return [id, c];
          if (patch.selected && !a.selected && a.other_workspace_id) return [id, c]; // never moved in bulk
          return [id, { ...c, ...patch }];
        }),
      ),
    );
  }

  async function save() {
    setBusy(true);
    setError(null);
    try {
      const byId = Object.fromEntries(conn.accounts.map((a) => [a.customer_id, a]));
      const out = Object.values(choices).map((c) => {
        const a = byId[c.customer_id];
        return { ...c, move: c.selected && !!a && !a.selected && !!a.other_workspace_id };
      });
      onSaved(await api.saveGoogleAdsAccounts(workspaceId, out, platform));
    } catch (err) {
      setError(handleError(err));
    } finally {
      setBusy(false);
    }
  }

  async function refresh() {
    setBusy(true);
    try {
      const c = await api.refreshGoogleAds(workspaceId, platform);
      setChoices((prev) => {
        const next = { ...prev };
        for (const a of c.accounts) {
          next[a.customer_id] ??= { customer_id: a.customer_id, selected: false, history_months: c.default_history_months };
        }
        return next;
      });
      onSaved(c);
    } catch (err) {
      setError(handleError(err));
    } finally {
      setBusy(false);
    }
  }

  const disabled = busy || !conn.can_manage;
  return (
    <div className="stack" style={{ gap: 20 }}>
      <section className="stack" style={{ gap: 10 }}>
        <div className="spread">
          <h2>How much history?</h2>
          <span className="xsmall muted">{source} keeps daily data for {conn.max_daily_history_months} months</span>
        </div>
        <div className="choice-grid">
          {options.map((o) => (
            <button
              key={o.months}
              type="button"
              className="choice"
              aria-pressed={common === o.months}
              disabled={disabled || selected.length === 0}
              onClick={() => setAll({ history_months: o.months }, true)}
            >
              <strong>{o.title}</strong>
              <span className="xsmall muted">{o.sub}</span>
            </button>
          ))}
        </div>
        {common === null && selected.length > 0 && <span className="hint">Accounts use different history lengths. Pick one above to use it for all.</span>}
      </section>

      <section className="card" style={{ overflow: "hidden" }}>
        <div className="card-head" style={{ paddingBottom: 12 }}>
          <h2>
            Ad accounts <span className="muted" style={{ fontWeight: 400 }}>{selectable.length}</span>
          </h2>
          <div className="row">
            {free.length > 1 && (
              <button className="btn btn-ghost btn-sm" disabled={disabled} onClick={() => setAll({ selected: !allOn })}>
                {allOn ? "Clear all" : "Select all"}
              </button>
            )}
            <button className="btn btn-ghost btn-sm" disabled={busy} onClick={refresh} title={`Fetch the account list from ${source} again`}>
              <IconRefresh /> Refresh list
            </button>
          </div>
        </div>
        <div className="acct-list" style={{ borderTop: "1px solid var(--line)" }}>
          {conn.accounts.map((a) => (
            <AccountLine
              key={a.customer_id}
              account={a}
              choice={choices[a.customer_id]}
              options={options}
              disabled={disabled}
              onChange={(c) => setChoices((prev) => ({ ...prev, [c.customer_id]: c }))}
            />
          ))}
        </div>
        <div className="card-foot">
          <span className="small muted tabular">
            {selected.length} of {selectable.length} selected
            {common ? ` · ${historyLabel(common, conn.max_daily_history_months)} of history` : ""}
          </span>
          <div className="row">
            {onCancel && (
              <button className="btn btn-ghost" onClick={onCancel} disabled={busy}>
                Cancel
              </button>
            )}
            <button className="btn btn-primary" disabled={disabled || selected.length === 0} onClick={save}>
              {busy ? "Saving…" : mode === "onboarding" ? "Start import" : "Save changes"}
              {mode === "onboarding" && <IconArrowRight />}
            </button>
          </div>
        </div>
      </section>
      {!conn.can_manage && <span className="hint">Only owners, admins and managers can change which accounts are imported.</span>}
      {error && <span className="error-text">{error}</span>}
    </div>
  );
}
