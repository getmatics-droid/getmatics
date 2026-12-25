"use client";

import { useEffect, useState } from "react";
import { api, Me } from "@/lib/api";
import { Brand } from "@/components/AppShell";
import { IconArrowRight, IconCheckCircle, IconLock } from "@/components/icons";
import { Sparkline } from "@/components/charts";
import { LegalFooter } from "@/components/Legal";

const SAMPLE = [32, 35, 31, 38, 41, 39, 44, 47, 43, 49, 52, 50, 56, 58];

function Preview() {
  // An illustration with made-up numbers, marked as a sample.
  const tiles = [
    { label: "Spend", value: "$12.4K", delta: "▲ 4.2%", tone: "neutral" },
    { label: "Conv. value (Google)", value: "$48.9K", delta: "▲ 12.8%", tone: "good" },
    { label: "ROAS", value: "3.94×", delta: "▲ 8.3%", tone: "good" },
  ];
  return (
    <div className="preview" aria-hidden="true">
      <div className="spread" style={{ marginBottom: 12 }}>
        <span className="small" style={{ fontWeight: 500 }}>
          Overview
        </span>
        <span className="chip">Sample data</span>
      </div>
      <div className="card" style={{ boxShadow: "none" }}>
        <div className="kpis" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
          {tiles.map((t, i) => (
            <div className="kpi-cell" key={t.label}>
              <div className="kpi" aria-pressed={i === 1} style={{ cursor: "default" }}>
                <span className="kpi-label">{t.label}</span>
                <span className="kpi-value" style={{ fontSize: 22 }}>
                  {t.value}
                </span>
                <span className={`delta ${t.tone}`}>
                  {t.delta} <span className="base">vs prev.</span>
                </span>
              </div>
            </div>
          ))}
        </div>
        <div style={{ padding: "4px 18px 16px" }}>
          <Sparkline values={SAMPLE} tone="money" width={540} height={90} />
        </div>
      </div>
    </div>
  );
}

export default function Home() {
  const [me, setMe] = useState<Me | null>(null);
  useEffect(() => {
    api.me().then(setMe).catch(() => undefined);
  }, []);

  return (
    <div className="landing">
      <section className="landing-hero">
        <Brand />
        <div>
          <span className="eyebrow">Business intelligence for owners and agencies</span>
          <h1>Your entire business. One intelligence.</h1>
          <p className="lede">
            Connect your business data, understand performance and make smarter decisions with AI. Google Ads
            works today; more data sources are on the way.
          </p>
        </div>
        <ul className="checklist">
          <li>
            <IconCheckCircle /> Manager (MCC) and client accounts, side by side
          </li>
          <li>
            <IconCheckCircle /> Up to 4 years of history, refreshed every few hours
          </li>
          <li>
            <IconCheckCircle /> CSV exports for every report
          </li>
        </ul>
        <Preview />
      </section>

      <section className="landing-auth">
        <div className="auth-card">
          {me ? (
            <>
              <div className="onb-title">
                <h1>Welcome back</h1>
                <p>Signed in as {me.email}.</p>
              </div>
              <a className="btn btn-primary btn-lg btn-block" href="/app/">
                Open getmatics <IconArrowRight />
              </a>
              <a className="btn btn-ghost btn-block" href="/auth/logout">
                Use another account
              </a>
            </>
          ) : (
            <>
              <div className="onb-title">
                <h1>Get started</h1>
                <p>Create an account or sign in. Setup takes about two minutes.</p>
              </div>
              <div className="stack" style={{ gap: 10 }}>
                <a className="btn btn-primary btn-lg btn-block" href="/auth/login">
                  Create account <IconArrowRight />
                </a>
                <a className="btn btn-secondary btn-lg btn-block" href="/auth/login">
                  Sign in
                </a>
              </div>
              <div className="row small muted" style={{ alignItems: "flex-start" }}>
                <IconLock style={{ marginTop: 2, flex: "none" }} />
                <span>Read-only access to Google Ads. We never change your campaigns.</span>
              </div>
            </>
          )}
        </div>
        <LegalFooter />
      </section>
    </div>
  );
}
