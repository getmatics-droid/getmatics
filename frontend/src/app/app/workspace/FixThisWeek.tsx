"use client";

/*
 * Fix this week: the three actions with the most money at stake, Done and Dismiss, and
 * whether each finished fix worked (backend metrics/fixes.py).
 *
 * Self-contained: it loads its own data and always looks at the last 28 complete days,
 * whatever dates the page shows. It follows the page's account and platform.
 */

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, Fix, FixList, FixResult, FixState } from "@/lib/api";
import type { AdvLevel } from "@/lib/modules";
import { fmtDay, money } from "@/lib/format";
import { handleError } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { IconCheck, IconCheckCircle, IconChevronDown, IconInfo } from "@/components/icons";
import { Chip, Tone } from "@/components/ui";

const STATE: Record<FixState, { label: string; tone: Tone }> = {
  checking: { label: "Checking", tone: "busy" },
  worked: { label: "Worked", tone: "good" },
  partly: { label: "Partly worked", tone: "warn" },
  not_yet: { label: "Not yet", tone: "bad" },
  unclear: { label: "Too little data", tone: "neutral" },
  unavailable: { label: "Can't measure", tone: "neutral" },
};

/** "1 worked, 2 checking": the results in one line. */
function tally(results: FixResult[]): string {
  return (Object.keys(STATE) as FixState[])
    .map((k) => ({ n: results.filter((r) => r.result.state === k).length, label: STATE[k].label.toLowerCase() }))
    .filter((x) => x.n > 0)
    .map((x) => `${x.n} ${x.label}`)
    .join(", ");
}

/** Red: money spent for nothing. Amber: worth a look. Green: a chance to grow. */
const urgency = (f: Fix) => (f.amount === null && f.kind === "raise_budget" ? "grow" : f.kind === "campaign_zero" || f.kind === "tracking" ? "high" : "mid");

const LEVEL: Partial<Record<Fix["kind"], AdvLevel>> = { search_terms: "search_terms", keywords: "keywords", products: "products" };

function detailsHref(workspaceId: string, f: Fix, window: FixList["window"]) {
  const level = LEVEL[f.kind];
  const params = `&range=custom&start=${window.start}&end=${window.end}&platform=${f.platform}&account=${encodeURIComponent(f.account)}`;
  if (level) return workspaceHref(workspaceId, "campaigns", `${params}&level=${level}`);
  return workspaceHref(workspaceId, "campaigns", f.campaign ? `${params}&campaign=${encodeURIComponent(`${f.account}~${f.campaign}`)}` : params);
}

export function FixThisWeek({ workspaceId, account = "", platform = "" }: { workspaceId: string; account?: string; platform?: string }) {
  const [state, setState] = useState<{ key: string; list: FixList } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState("");
  const [reload, setReload] = useState(0);
  const [openKey, setOpenKey] = useState<string | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const key = `${workspaceId}|${account}|${platform}`;
  const current = useRef(key);
  current.current = key;
  const filter = { account: account || undefined, platform: platform || undefined };

  useEffect(() => {
    let live = true;
    setError(null);
    api
      .fixes(workspaceId, { account: account || undefined, platform: platform || undefined })
      .then((list) => live && setState({ key, list }))
      .catch((err) => live && setError(handleError(err, "Could not load this list.")));
    return () => {
      live = false;
    };
  }, [workspaceId, account, platform, key, reload]);

  const change = async (call: Promise<FixList>, done: string) => {
    setBusy(true);
    setError(null);
    setSaid("");
    try {
      const list = await call;
      if (current.current !== key) return; // the page moved on to another account
      setState({ key, list });
      setSaid(done);
      heading.current?.focus(); // the button that was pressed is gone
    } catch (err) {
      if (current.current === key) setError(handleError(err, "Could not save that."));
    } finally {
      setBusy(false);
    }
  };

  // Never show one account's list under another's name while it loads.
  const list = state?.key === key ? state.list : null;
  const restore = (id: string, title: string) => change(api.restoreFix(workspaceId, filter, id), `${title} can come back on the list.`);

  const result = (r: FixResult) => (
    <li key={r.id} className="fix-result">
      <Chip tone={STATE[r.result.state].tone}>{STATE[r.result.state].label}</Chip>
      <div className="fix-body">
        <span className="small" style={{ fontWeight: 600 }}>
          {r.title}
        </span>
        <p className="fix-text">
          {r.account_name && `${r.account_name}. `}Done {fmtDay(r.acted_on)}. {r.result.detail}
          {r.result.check_on && ` First result on ${fmtDay(r.result.check_on)}.`}
          {r.result.may_change && " This can still change as late conversions arrive."}
        </p>
      </div>
      {list?.can_edit && (
        <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Undo: ${r.title}`} onClick={() => restore(r.id, r.title)}>
          Undo
        </button>
      )}
    </li>
  );

  return (
    <section className="fixes" aria-labelledby="fixes-title" aria-busy={busy || (!list && !error)}>
      <div className="fixes-head">
        <h2 id="fixes-title" ref={heading} tabIndex={-1} style={{ outline: "none" }}>
          Fix this week
        </h2>
        {list && (
          <span className="xsmall muted">
            By money at stake, {fmtDay(list.window.start)} – {fmtDay(list.window.end)}
          </span>
        )}
      </div>
      <div>
        <span className="sr-only" role="status">
          {said}
        </span>
        {error && (
          <p className="small" role="alert" style={{ color: "var(--down)" }}>
            {error}{" "}
            <button className="btn btn-secondary btn-sm" onClick={() => setReload((n) => n + 1)}>
              Reload the list
            </button>
          </p>
        )}
        {!list ? (
          !error && <p className="small muted">Finding what to fix first…</p>
        ) : list.fixes.length === 0 ? (
          <div className="row small muted" style={{ padding: "8px 0" }}>
            {list.status === "ok" ? <IconCheckCircle style={{ color: "var(--up)" }} /> : <IconInfo />}
            {list.status === "ok"
              ? list.results.length || list.dismissed.length
                ? "Nothing else to fix right now."
                : "Nothing crossed our limits in the last 28 days."
              : list.status === "mixed_currency"
                ? "Your ad accounts use different currencies, so they can't be ranked together. Pick one account to see its list."
                : "There was no ad spend in the last 28 days, so there is nothing to rank."}
          </div>
        ) : (
          <ol className="fix-list">
            {list.fixes.map((f) => {
              const open = openKey === f.key;
              return (
                <li key={f.key} className={`fix ${open ? "open" : ""}`}>
                  <button type="button" className="fix-row" aria-expanded={open} onClick={() => setOpenKey(open ? null : f.key)}>
                    <i className={`fix-dot ${urgency(f)}`} aria-hidden="true" />
                    <span className="fix-title">{f.title}</span>
                    <strong className={`tabular ${f.amount === null ? "good-text" : ""}`}>{f.amount === null ? "Room to grow" : money(f.amount, f.currency)}</strong>
                    <IconChevronDown size={14} />
                  </button>
                  {open && (
                    <div className="fix-body">
                      <p className="fix-text muted">{[f.amount !== null && f.amount_note.charAt(0).toUpperCase() + f.amount_note.slice(1), f.account_name].filter(Boolean).join(" · ")}</p>
                      <p className="fix-text">
                        {f.detail}{" "}
                        <Link className="nowrap" href={detailsHref(workspaceId, f, list.window)} aria-label={`See the numbers: ${f.title}`}>
                          See the numbers
                        </Link>
                      </p>
                      <p className="fix-text">{f.action}</p>
                      {f.confidence === "low" && <p className="fix-text muted">There is little data behind this one, so look closer before you act.</p>}
                      {f.items.length > 0 && (
                        <details className="fix-items">
                          <summary>Show all {f.items.length}</summary>
                          <ul>
                            {f.items.map((x) => (
                              <li key={x.label}>
                                <span>{x.label}</span>
                                <span className="tabular">{x.value}</span>
                              </li>
                            ))}
                          </ul>
                        </details>
                      )}
                      {list.can_edit && (
                        <div className="fix-actions">
                          <button className="btn btn-secondary btn-sm" disabled={busy} aria-label={`Done: ${f.title}`} onClick={() => change(api.actOnFix(workspaceId, filter, f.key, "done"), `${f.title} is marked done.`)}>
                            <IconCheck size={14} /> Done
                          </button>
                          <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Dismiss: ${f.title}`} onClick={() => change(api.actOnFix(workspaceId, filter, f.key, "dismissed"), `${f.title} is dismissed.`)}>
                            Dismiss
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        {list && list.more > 0 && (
          <p className="xsmall muted">
            {list.more} more waiting. Finish or dismiss one to see the next.
          </p>
        )}

        {list && list.results.length > 0 && (
          <details className="fix-sub">
            <summary>
              <strong>Did your fixes work?</strong> <span className="muted">{tally(list.results)}</span>
            </summary>
            <ul className="fix-results">{list.results.map(result)}</ul>
            <p className="xsmall muted">Compares the days since each fix with the 28 days before it. Other changes in that time count too.</p>
          </details>
        )}

        {list && list.dismissed.length > 0 && (
          <details className="fix-sub">
            <summary>Dismissed ({list.dismissed.length})</summary>
            <ul className="fix-results">
              {list.dismissed.map((d) => (
                <li key={d.id} className="spread small" style={{ padding: "6px 0" }}>
                  <span>
                    {d.title} <span className="muted">· {d.account_name && `${d.account_name} · `}{fmtDay(d.acted_on)}</span>
                  </span>
                  {list.can_edit && (
                    <button className="btn btn-ghost btn-sm" disabled={busy} aria-label={`Put back: ${d.title}`} onClick={() => restore(d.id, d.title)}>
                      Put back
                    </button>
                  )}
                </li>
              ))}
            </ul>
          </details>
        )}
        {list && list.notes.length > 0 && (
          <p className="xsmall muted" style={{ marginTop: 10 }}>
            {list.notes[0]}
          </p>
        )}
      </div>
    </section>
  );
}
