"use client";

import type { ReactNode } from "react";
import type { Me } from "@/lib/api";
import { Brand } from "./AppShell";
import { IconCheck, IconLock, IconLogout } from "./icons";
import { Progress } from "./ui";

export type OnboardingStep = "account" | "type" | "business" | "goals" | "store" | "connect" | "accounts" | "import";

const STEPS: { id: OnboardingStep; title: string; sub: string }[] = [
  { id: "account", title: "Create your account", sub: "Signed in" },
  { id: "type", title: "How you'll use it", sub: "Own business or clients" },
  { id: "business", title: "Business profile", sub: "Edit any time" },
  { id: "goals", title: "Goals", sub: "Optional" },
  { id: "store", title: "Connect Shopify", sub: "Optional" },
  { id: "connect", title: "Connect Google Ads", sub: "Read-only access" },
  { id: "accounts", title: "Choose ad accounts", sub: "And how much history" },
  { id: "import", title: "Import your data", sub: "Runs in the background" },
];

export function OnboardingLayout({
  me,
  step,
  wide = false,
  children,
}: {
  me: Me | null;
  step: OnboardingStep;
  wide?: boolean;
  children: ReactNode;
}) {
  const index = STEPS.findIndex((s) => s.id === step);
  return (
    <div className="onb">
      <aside className="onb-side">
        <Brand />
        <div style={{ display: "grid", gap: 10 }}>
          <span className="xsmall muted" style={{ paddingLeft: 10 }}>
            Set up · step {index + 1} of {STEPS.length}
          </span>
          <ol className="steps">
            {STEPS.map((s, i) => (
              <li key={s.id} className={`step ${i < index ? "done" : i === index ? "current" : ""}`} aria-current={i === index ? "step" : undefined}>
                <span className="step-dot">{i < index ? <IconCheck size={13} /> : i + 1}</span>
                <span>
                  <div className="step-title">{s.title}</div>
                  <div className="step-sub">{s.sub}</div>
                </span>
              </li>
            ))}
          </ol>
        </div>
        <div style={{ marginTop: "auto", display: "grid", gap: 14 }}>
          <div className="row small muted" style={{ alignItems: "flex-start" }}>
            <IconLock style={{ marginTop: 2, flex: "none" }} />
            <span>We only read your data. We never change campaigns, budgets or bids.</span>
          </div>
          {me && (
            <div className="spread small">
              <span className="muted truncate">{me.email}</span>
              <a className="btn btn-ghost btn-sm" href="/auth/logout">
                <IconLogout /> Sign out
              </a>
            </div>
          )}
        </div>
      </aside>
      <main className="onb-main">
        <div className={`onb-panel ${wide ? "wide" : ""}`}>
          <div className="onb-mobile-steps">
            <Brand />
            <div className="spread xsmall muted">
              <span>
                Step {index + 1} of {STEPS.length} · {STEPS[index].title}
              </span>
            </div>
            <Progress value={((index + 1) / STEPS.length) * 100} />
          </div>
          {children}
        </div>
      </main>
    </div>
  );
}

export function StepTitle({ eyebrow, title, children }: { eyebrow?: string; title: string; children?: ReactNode }) {
  return (
    <div className="onb-title">
      {eyebrow && <span className="small" style={{ color: "var(--accent)", fontWeight: 500 }}>{eyebrow}</span>}
      <h1>{title}</h1>
      {children && <p>{children}</p>}
    </div>
  );
}
