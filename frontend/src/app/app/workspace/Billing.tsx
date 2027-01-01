"use client";

/*
 * Settings > Billing & Plan: this workspace's plan, what Pro costs, credits for in-app
 * questions and the referral link. Paying, cancelling, cards and invoices happen on
 * Stripe's own pages; coming back, the plan is read from Stripe right away. A workspace
 * that connected a Shopify store before paying approves the plan at Shopify instead, never
 * sees Stripe, and cancels here because Shopify has no page for that.
 */

import { useEffect, useRef, useState } from "react";
import { api, Billing, BillingInterval, Plan, Workspace } from "@/lib/api";
import { fmtDay, money } from "@/lib/format";
import { FREE_DAYS } from "@/lib/plan";
import { handleError } from "@/lib/session";
import { IconAlert, IconCheck, IconCheckCircle, IconExternal, IconLock, IconSpark } from "@/components/icons";
import { ErrorState, LoadingState } from "@/components/states";
import { Chip, Note, Segmented } from "@/components/ui";

const FREE: { text: string; included: boolean }[] = [
  { text: "1 workspace", included: true },
  { text: "Connect all your data sources", included: true },
  { text: `Figures for the last ${FREE_DAYS} days`, included: true },
  { text: "Basic insights", included: true },
  { text: "ChatGPT and Claude", included: false },
  { text: "Reports and downloads", included: false },
  { text: "Fix this week", included: false },
];
const PRO = [
  "Everything, for this workspace",
  "Ask ChatGPT and Claude about your data",
  "Client reports and downloads",
  "Your full imported history",
  "All insights and Fix this week",
  "In-app questions every day",
];

const day = (iso: string) => fmtDay(iso.slice(0, 10), true);

export function BillingSection({ workspace, onPlan }: { workspace: Workspace; onPlan: (plan: Plan) => void }) {
  const [b, setB] = useState<Billing | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [paid, setPaid] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [retry, setRetry] = useState(0);
  const [interval, setInterval] = useState<BillingInterval>("year");
  const tellPage = useRef(onPlan);
  tellPage.current = onPlan;
  const waiting = useRef(false); // back from paying, not on Pro yet: ask the payment service again

  useEffect(() => {
    let live = true;
    const url = new URL(window.location.href);
    const checkout = url.searchParams.get("checkout");
    const approved = url.searchParams.get("billing") === "shopify";
    const back = checkout !== null || url.searchParams.has("billing") || waiting.current;
    const paying = checkout !== null || approved || waiting.current;
    setError(null);
    (back ? api.billingRefresh(workspace.id, checkout ?? undefined) : api.billing(workspace.id))
      .then((x) => {
        if (!live) return;
        setB(x);
        waiting.current = paying && x.plan.name !== "pro";
        setPaid(paying);
        tellPage.current(x.plan);
        if (back) {
          url.searchParams.delete("checkout");
          url.searchParams.delete("billing");
          url.searchParams.delete("charge_id");
          window.history.replaceState(null, "", url.toString());
        }
      })
      .catch((err) => live && setError(handleError(err, "Could not load your plan.")));
    return () => {
      live = false;
    };
  }, [workspace.id, retry]);

  // Back from Stripe with the browser's Back button, the page may be shown as it was left.
  useEffect(() => {
    const shown = (e: PageTransitionEvent) => e.persisted && setBusy(false);
    window.addEventListener("pageshow", shown);
    return () => window.removeEventListener("pageshow", shown);
  }, []);

  const go = async (call: Promise<{ url: string }>) => {
    setBusy(true);
    setActionError(null);
    try {
      window.location.href = (await call).url;
    } catch (err) {
      setActionError(handleError(err, "Could not open the payment page."));
      setBusy(false);
    }
  };

  if (error && !b) return <ErrorState title="Could not load your plan" message={error} onRetry={() => setRetry((n) => n + 1)} />;
  if (!b) return <LoadingState label="Loading your plan" />;

  const { plan, subscription: sub, credits } = b;
  if (plan.name === "off" || plan.name === "included") {
    return (
      <section className="card">
        <div className="card-head">
          <h2 className="settings-h">Your plan</h2>
          <Chip tone="good">Everything included</Chip>
        </div>
        <div className="card-body">
          <p className="small muted">This workspace can use every feature. There is nothing to pay.</p>
        </div>
      </section>
    );
  }

  const pro = plan.name === "pro";
  const monthly = b.prices.month;
  const perMonth = b.prices.year / 12;
  const saves = monthly * 12 - b.prices.year;
  const price = (v: number) => money(Math.round(v * 100) / 100, b.currency).replace(/\.00$/, "");
  const portal = (action: Parameters<typeof api.billingPortal>[1]) => go(api.billingPortal(workspace.id, action));
  const shopify = b.provider === "shopify";
  const store = b.store ?? "your store";
  const buy = (every: BillingInterval) => go(api.billingCheckout(workspace.id, every));
  const cancelShopify = async () => {
    setBusy(true);
    setActionError(null);
    try {
      const x = await api.billingCancel(workspace.id);
      setB(x);
      setPaid(false);
      tellPage.current(x.plan);
    } catch (err) {
      setActionError(handleError(err, "Could not cancel the plan."));
    }
    setCancelling(false);
    setBusy(false);
  };
  const canAct = b.can_manage && b.can_pay;
  const who = !b.can_manage && <p className="small muted">Only owners and admins can change the plan.</p>;

  return (
    <>
      {b.test_mode && (
        <Note tone="warn" icon={<IconAlert />} title="Test mode">
          {shopify ? "Payments here are not real. Shopify marks the charge as a test and nothing is billed." : "Payments here are not real. Use Stripe's test card 4242 4242 4242 4242 with any future date and any CVC."}
        </Note>
      )}
      {actionError && (
        <Note tone="bad" icon={<IconAlert />} title="That did not work">
          {actionError}
        </Note>
      )}
      {paid && (
        <Note tone={pro ? "good" : "neutral"} icon={<IconCheckCircle />} title={pro ? "You're on Pro" : shopify ? "Waiting for Shopify's confirmation" : "Your payment is being confirmed"} action={!pro && <button className="btn btn-secondary btn-sm" onClick={() => setRetry((n) => n + 1)}>Check again</button>}>
          {pro ? `${workspace.name} now has every feature. Older history starts importing on the next sync.` : shopify ? "This can take a minute if you approved the plan. If you didn't, nothing is charged." : "This can take a minute. Nothing more to do."}
        </Note>
      )}
      {sub?.status === "past_due" && (
        <Note tone="warn" icon={<IconAlert />} title="Your last payment failed" action={canAct && <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => portal("card")}>Update card</button>}>
          Stripe tries again over the next days. Update the card to keep Pro.
        </Note>
      )}

      {sub && pro ? (
        <section className="card">
          <div className="card-head">
            <div>
              <h2 className="settings-h">Pro</h2>
              <span className="small muted">For {workspace.name}</span>
            </div>
            <Chip tone={sub.ends_at ? "warn" : "good"}>{sub.ends_at ? `Ends ${day(sub.ends_at)}` : "Active"}</Chip>
          </div>
          <div className="card-body stack" style={{ gap: 16 }}>
            <div>
              <div className="plan-price">
                <strong className="tabular">{price(sub.interval === "year" ? b.prices.year : monthly)}</strong>
                <span className="muted">{sub.interval === "year" ? "a year" : shopify ? "every 30 days" : "a month"}</span>
              </div>
              <p className="small muted">
                {sub.ends_at
                  ? `Cancelled. Everything keeps working until ${day(sub.ends_at)}, then nothing more is charged.`
                  : sub.period_end
                    ? `Renews on ${day(sub.period_end)}.`
                    : null}
                {shopify && !sub.ends_at && ` It is on the Shopify bill of ${store}.`}
              </p>
            </div>
            {shopify && canAct && cancelling ? (
              <div className="stack" style={{ gap: 10 }}>
                <p className="small">
                  Cancel Pro for {workspace.name}?{sub.period_end && ` It keeps working until ${day(sub.period_end)}, then nothing more is charged.`}
                </p>
                <div className="row wrap" style={{ gap: 8 }}>
                  <button className="btn btn-danger" disabled={busy} onClick={cancelShopify}>
                    {busy ? "Cancelling…" : "Cancel plan"}
                  </button>
                  <button className="btn btn-secondary" disabled={busy} onClick={() => setCancelling(false)}>
                    Keep Pro
                  </button>
                </div>
              </div>
            ) : shopify && canAct ? (
              <div className="row wrap" style={{ gap: 8 }}>
                <button className={`btn ${sub.interval === "month" ? "btn-primary" : "btn-secondary"}`} disabled={busy} onClick={() => buy(sub.ends_at ? (sub.interval ?? "month") : sub.interval === "year" ? "month" : "year")}>
                  {sub.ends_at ? "Keep Pro" : sub.interval === "year" ? "Switch to monthly" : `Pay annually, save ${price(saves)} a year`} <IconExternal size={14} />
                </button>
                {!sub.ends_at && (
                  <button className="btn btn-ghost" disabled={busy} onClick={() => setCancelling(true)}>
                    Cancel plan
                  </button>
                )}
              </div>
            ) : shopify && b.can_manage ? (
              <p className="small muted">Connect the store again in Integrations to change this plan.</p>
            ) : canAct ? (
              <div className="row wrap" style={{ gap: 8 }}>
                {!sub.ends_at && (
                  <button className={`btn ${sub.interval === "month" ? "btn-primary" : "btn-secondary"}`} disabled={busy} onClick={() => portal(sub.interval === "year" ? "month" : "year")}>
                    {sub.interval === "year" ? "Switch to monthly" : `Pay annually, save ${price(saves)} a year`}
                  </button>
                )}
                <button className="btn btn-secondary" disabled={busy} onClick={() => portal("manage")}>
                  {sub.ends_at ? "Keep Pro" : "Card and invoices"} <IconExternal size={14} />
                </button>
                {!sub.ends_at && (
                  <button className="btn btn-ghost" disabled={busy} onClick={() => portal("cancel")}>
                    Cancel plan
                  </button>
                )}
              </div>
            ) : (
              who
            )}
          </div>
        </section>
      ) : sub && shopify ? (
        <Note tone="bad" icon={<IconAlert />} title="Pro has stopped because a Shopify bill is unpaid">
          Your data is kept. Pay the open bill of {store} in Shopify under Settings, then Billing, and Pro comes back.
        </Note>
      ) : sub ? (
        <Note tone="bad" icon={<IconAlert />} title="Pro has stopped because a payment failed" action={canAct && <button className="btn btn-primary btn-sm" disabled={busy} onClick={() => portal("manage")}>Pay or cancel</button>}>
          Your data is kept. Pay the open invoice on Stripe to turn Pro back on.
        </Note>
      ) : (
        <section className="card">
          <div className="card-head">
            <div>
              <h2 className="settings-h">Choose a plan</h2>
              <span className="small muted">Priced per workspace: one business or one client.</span>
            </div>
            <Segmented
              label="How often to pay"
              value={interval}
              onChange={setInterval}
              options={[
                { value: "year", label: "Annually" },
                { value: "month", label: "Monthly" },
              ]}
            />
          </div>
          <div className="card-body stack" style={{ gap: 14 }}>
            {plan.name === "locked" && (
              <Note tone="neutral" icon={<IconLock />} title="This workspace needs Pro">
                Free covers one workspace per account, and yours is already in use. Everything here is kept.
              </Note>
            )}
            <div className="plan-grid">
              <div className="plan">
                <div className="spread">
                  <h3>Free</h3>
                  {plan.name === "free" && <Chip>Your plan</Chip>}
                </div>
                <div className="plan-price">
                  <strong className="tabular">{price(0)}</strong>
                </div>
                <p className="small muted plan-sub">No card needed</p>
                <ul>
                  {FREE.slice(0, 4).map((f) => (
                    <li key={f.text}>
                      <IconCheck size={16} /> {f.text}
                    </li>
                  ))}
                  <li>
                    <IconCheck size={16} /> {credits?.weekly ?? 5} questions a week in the app
                  </li>
                  {FREE.slice(4).map((f) => (
                    <li key={f.text} className="no">
                      <IconLock size={16} /> <span className="sr-only">Not included: </span>
                      {f.text}
                    </li>
                  ))}
                </ul>
              </div>
              <div className="plan pro">
                <div className="spread">
                  <h3>Pro</h3>
                  {interval === "year" && <Chip tone="good">Save {price(saves)} a year</Chip>}
                </div>
                <div className="plan-price">
                  <strong className="tabular">{price(interval === "year" ? perMonth : monthly)}</strong>
                  <span className="muted">a month</span>
                </div>
                <p className="small muted plan-sub">{interval === "year" ? `${price(b.prices.year)} paid once a year` : shopify ? "Paid every 30 days" : "Paid every month"}</p>
                <ul>
                  {PRO.map((f) => (
                    <li key={f}>
                      <IconCheck size={16} /> {f}
                    </li>
                  ))}
                </ul>
                {canAct ? (
                  <button className="btn btn-primary" disabled={busy} onClick={() => buy(interval)}>
                    {busy ? (shopify ? "Opening Shopify…" : "Opening Stripe…") : "Get Pro"}
                  </button>
                ) : (
                  who || <p className="small muted">{shopify ? "Connect your Shopify store again in Integrations to upgrade." : "Payments are not open yet."}</p>
                )}
              </div>
            </div>
            <p className="xsmall muted">
              {shopify
                ? `You approve the plan in Shopify and it goes on the Shopify bill of ${store}. Connecting the store itself is free. Prices are in US dollars, and Shopify adds tax where it applies.`
                : "Paid securely with Stripe. Prices are without tax, which is added at checkout where it applies."}{" "}
              Pro renews automatically until you cancel. Cancel any time: it keeps working until the end of the time you paid for. See the <a href="/terms/#refunds">refund terms</a>.
            </p>
          </div>
        </section>
      )}

      {credits && (plan.name === "free" || credits.earned > 0) && (
        <section className="card">
          <div className="card-head">
            <div>
              <h2 className="settings-h">Credits for in-app questions</h2>
              <span className="small muted">One question uses one credit.</span>
            </div>
          </div>
          <div className="card-body">
            <div className="credit-grid">
              {plan.name === "free" && (
                <div>
                  <span className="small ink-2">This week</span>
                  <strong className="tabular">
                    {credits.weekly_left} <span className="muted small">of {credits.weekly} left</span>
                  </strong>
                  <div className="meter">
                    <div style={{ width: `${credits.weekly ? (credits.weekly_left / credits.weekly) * 100 : 0}%` }} />
                  </div>
                  <span className="xsmall muted">New credits on {day(credits.resets_on)}</span>
                </div>
              )}
              <div>
                <span className="small ink-2">Earned</span>
                <strong className="tabular">{credits.earned}</strong>
                <span className="xsmall muted">{pro ? "Used after the day's questions run out. They don't expire." : "Used after the weekly ones. They don't expire."}</span>
              </div>
            </div>
          </div>
        </section>
      )}
      {b.referral && <Referral r={b.referral} />}
    </>
  );
}

function Referral({ r }: { r: NonNullable<Billing["referral"]> }) {
  const [copied, setCopied] = useState(false);
  return (
    <section className="card">
      <div className="card-head">
        <div>
          <h2 className="settings-h">
            <IconSpark size={18} style={{ color: "var(--accent)", verticalAlign: "-3px" }} /> Earn {r.credits_each} credits
          </h2>
          <span className="small muted">Share your link. You get {r.credits_each} credits when someone new signs up with it and buys a plan.</span>
        </div>
      </div>
      <div className="card-body stack" style={{ gap: 10 }}>
        <div className="row wrap" style={{ gap: 8 }}>
          <input className="input grow" style={{ minWidth: 200 }} readOnly value={r.link} aria-label="Your referral link" onFocus={(e) => e.target.select()} />
          <button
            className="btn btn-secondary"
            onClick={async () => {
              await navigator.clipboard.writeText(r.link);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
          >
            {copied ? "Copied" : "Copy link"}
          </button>
        </div>
        <p className="small muted" aria-live="polite">
          {r.joined === 0 ? "Nobody has signed up with your link yet." : `${r.joined} signed up, ${r.paid} bought a plan.`}
        </p>
      </div>
    </section>
  );
}
