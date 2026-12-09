"use client";

import { ReactNode } from "react";
import { IconChat, IconCheck, IconLock } from "@/components/icons";
import { Chip } from "@/components/ui";

const EXAMPLES = [
  "Which campaigns spent the most last week without a sale?",
  "How did ROAS change this month compared with last month?",
  "Which search terms should I add as negatives?",
];

export function AiConnections({ head }: { head: ReactNode }) {
  return (
    <>
      {head}
      <div className="stack">
        <section className="card" style={{ overflow: "hidden" }}>
          <div className="card-pad stack" style={{ gap: 18 }}>
            <div className="row" style={{ gap: 14 }}>
              <span className="icon-sq lg accent">
                <IconChat size={20} />
              </span>
              <div className="grow">
                <div className="row">
                  <h2>ChatGPT</h2>
                  <Chip>Coming soon</Chip>
                </div>
                <span className="small muted">Ask questions about this workspace&apos;s Google Ads data in plain words.</span>
              </div>
              <button className="btn btn-primary" disabled>
                Connect
              </button>
            </div>
            <div className="grid-12" style={{ gap: 12 }}>
              {EXAMPLES.map((e) => (
                <div key={e} className="span-4" style={{ background: "var(--soft)", borderRadius: 12, padding: "12px 14px" }}>
                  <span className="small ink-2">“{e}”</span>
                </div>
              ))}
            </div>
          </div>
          <div className="card-foot" style={{ justifyContent: "flex-start", gap: 20, flexWrap: "wrap" }}>
            <span className="row small muted">
              <IconLock /> Read-only, this workspace only
            </span>
            <span className="row small muted">
              <IconCheck /> Revoke here at any time
            </span>
          </div>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>Active connections</h2>
          </div>
          <div className="empty" style={{ paddingTop: 24 }}>
            <p>Apps you allow to read this workspace appear here, with the date they last used it and a button to revoke access.</p>
          </div>
        </section>
      </div>
    </>
  );
}
