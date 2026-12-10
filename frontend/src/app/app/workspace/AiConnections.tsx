"use client";

import { ReactNode, useCallback, useEffect, useState } from "react";
import { IconChat, IconCheck, IconLink, IconLock } from "@/components/icons";
import { Chip, Empty, Note, Skeleton } from "@/components/ui";
import { ErrorState } from "@/components/states";
import { AiConnection, AiConnections as Connections, api } from "@/lib/api";
import { ago, fmtDay } from "@/lib/format";

const EXAMPLES = [
  "Which campaigns spent the most last week without a conversion?",
  "How did ROAS change this month compared with last month?",
  "Which search terms should I add as negatives?",
];

function CopyField({ value }: { value: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="row" style={{ gap: 8 }}>
      <code className="mono grow" style={{ padding: "8px 10px", overflowX: "auto", whiteSpace: "nowrap" }}>
        {value}
      </code>
      <button
        className="btn btn-sm"
        onClick={async () => {
          await navigator.clipboard.writeText(value);
          setCopied(true);
          setTimeout(() => setCopied(false), 1500);
        }}
      >
        {copied ? <IconCheck /> : null}
        {copied ? "Copied" : "Copy"}
      </button>
    </div>
  );
}

function ConnectionRow({ c, onRevoke }: { c: AiConnection; onRevoke: () => Promise<void> }) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  return (
    <div className="row" style={{ padding: "14px 20px", borderTop: "1px solid var(--line)", gap: 14, flexWrap: "wrap" }}>
      <span className="icon-sq accent">
        <IconChat />
      </span>
      <div className="grow" style={{ minWidth: 180 }}>
        <div className="row" style={{ gap: 8 }}>
          <strong>{c.app_name}</strong>
          {c.client_host && <span className="small muted">{c.client_host}</span>}
        </div>
        <span className="small muted">
          Read-only · connected {fmtDay(c.created_at.slice(0, 10), true)} · last used {ago(c.last_used_at)}
        </span>
      </div>
      {confirm ? (
        <div className="row" style={{ gap: 8 }}>
          <button
            className="btn btn-sm btn-danger"
            disabled={busy}
            onClick={async () => {
              setBusy(true);
              try {
                await onRevoke();
              } finally {
                setBusy(false);
              }
            }}
          >
            Revoke access
          </button>
          <button className="btn btn-sm btn-ghost" onClick={() => setConfirm(false)} disabled={busy}>
            Keep
          </button>
        </div>
      ) : (
        <button className="btn btn-sm" onClick={() => setConfirm(true)}>
          Revoke
        </button>
      )}
    </div>
  );
}

export function AiConnections({ workspaceId, head }: { workspaceId: string; head: ReactNode }) {
  const [data, setData] = useState<Connections | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.aiConnections(workspaceId));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load connections.");
    }
  }, [workspaceId]);

  useEffect(() => {
    load();
  }, [load]);

  const active = data?.connections ?? [];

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
                  {active.length > 0 ? (
                    <Chip tone="good" dot>
                      Connected
                    </Chip>
                  ) : (
                    <Chip>Not connected</Chip>
                  )}
                </div>
                <span className="small muted">Ask questions about this workspace&apos;s Google Ads data in plain words.</span>
              </div>
            </div>
            <div className="grid-12" style={{ gap: 12 }}>
              {EXAMPLES.map((e) => (
                <div key={e} className="span-4" style={{ background: "var(--soft)", borderRadius: 12, padding: "12px 14px" }}>
                  <span className="small ink-2">“{e}”</span>
                </div>
              ))}
            </div>
            <div className="stack" style={{ gap: 10 }}>
              <div style={{ fontWeight: 500 }}>How to connect</div>
              <ol className="small ink-2" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
                <li>
                  In ChatGPT on the web, open <strong>Plugins</strong>, press <strong>+</strong> and choose{" "}
                  <strong>Add custom MCP server</strong>.
                </li>
                <li>Paste this address and choose OAuth sign-in:</li>
              </ol>
              {data ? <CopyField value={data.mcp_url} /> : <Skeleton h={36} />}
              <ol start={3} className="small ink-2" style={{ margin: 0, paddingLeft: 18, display: "grid", gap: 6 }}>
                <li>Sign in to getmatics when asked, pick this workspace and press Allow.</li>
              </ol>
              <Note icon={<IconLink />}>
                Until the getmatics plugin is listed in ChatGPT, adding a custom server needs a ChatGPT plan that allows it (Pro, Business, Enterprise or
                Edu). Any app that supports MCP with OAuth can connect the same way.
              </Note>
            </div>
          </div>
          <div className="card-foot" style={{ justifyContent: "flex-start", gap: 20, flexWrap: "wrap" }}>
            <span className="row small muted">
              <IconLock /> Read-only, one workspace per connection
            </span>
            <span className="row small muted">
              <IconCheck /> Revoke here at any time
            </span>
          </div>
        </section>
        <section className="card" style={{ overflow: "hidden" }}>
          <div className="card-head">
            <h2>Active connections</h2>
          </div>
          {error && (
            <div className="card-pad">
              <ErrorState title="Could not load connections" message={error} onRetry={() => void load()} />
            </div>
          )}
          {!data && !error && (
            <div className="card-pad" aria-busy="true">
              <span className="sr-only">Loading…</span>
              <Skeleton h={44} />
            </div>
          )}
          {data && active.length === 0 && (
            <Empty title="No apps connected yet">
              Apps you allow to read this workspace appear here, with the date they last used it and a button to revoke access.
            </Empty>
          )}
          {active.map((c) => (
            <ConnectionRow
              key={c.id}
              c={c}
              onRevoke={async () => {
                await api.revokeAiConnection(c.id);
                await load();
              }}
            />
          ))}
        </section>
      </div>
    </>
  );
}
