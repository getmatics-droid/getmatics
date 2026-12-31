"use client";

import { ReactNode, useCallback, useEffect, useState } from "react";
import { ClaudeMark, GoogleAdsMark, IconArrowRight, IconBars, IconCampaigns, IconCart, IconChat, IconCheck, IconCursor, IconExternal, IconGlobe, IconLink, IconLock, IconSearch, IconSend, IconSpark, IconTarget, IconTrend, IconUsers } from "@/components/icons";
import { Chip, Empty, Note, Skeleton } from "@/components/ui";
import { ErrorState } from "@/components/states";
import { ProCard } from "@/components/ProGate";
import { usePlan } from "@/lib/plan";
import { AiConnection, AiConnections as Connections, api } from "@/lib/api";
import { CLAUDE_LISTING_URL } from "@/lib/assistants";
import { ago, fmtDay } from "@/lib/format";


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

/** What the connected AI app can read here. null: not known (still loading, or it could not be read). */
export interface AiSources {
  ads: boolean | null;
  store: boolean | null;
  /** The store is connected, but its order history is still importing. */
  storeImporting: boolean;
  analytics: boolean | null;
  search: boolean | null;
  /** False where Google Analytics and Search Console are switched off for this person. */
  webEnabled: boolean;
}

type Question = { q: string; icon: ReactNode };

const STORE_QUESTIONS: Question[] = [
  { q: "What are my best-selling products in the last 30 days?", icon: <IconCart /> },
  { q: "How did my net sales change this month compared with last month?", icon: <IconTrend /> },
  { q: "What is my average order value?", icon: <IconBars /> },
  { q: "How many of my customers are returning customers?", icon: <IconUsers /> },
];

const ADS_QUESTIONS: Question[] = [
  { q: "Which campaigns spent the most last week without a conversion?", icon: <IconTarget /> },
  { q: "How did ROAS change this month compared with last month?", icon: <IconTrend /> },
  { q: "Which search terms should I add as negatives?", icon: <IconSearch /> },
  { q: "Which devices bring the cheapest conversions?", icon: <IconCursor /> },
];

const ANALYTICS_QUESTION: Question = { q: "Which channels bring the most visits to my website?", icon: <IconGlobe /> };
const SEARCH_QUESTION: Question = { q: "Which Google searches bring the most clicks to my website?", icon: <IconSearch /> };

/** Questions the connected data can answer; a mix while nothing is connected. */
function suggestedQuestions(s: AiSources): Question[] {
  const web = [...(s.analytics ? [ANALYTICS_QUESTION] : []), ...(s.search ? [SEARCH_QUESTION] : [])];
  const both = Boolean(s.store) === Boolean(s.ads);
  const store = both ? STORE_QUESTIONS.slice(0, 2) : s.store ? STORE_QUESTIONS : [];
  const ads = both ? ADS_QUESTIONS.slice(0, 2) : s.ads ? ADS_QUESTIONS : [];
  return (s.store || s.ads ? [...store, ...ads, ...web] : web.length ? web : [...store, ...ads]).slice(0, 5);
}

/** "store sales, advertising and website traffic": only what is connected. */
function readableData(s: AiSources): string {
  const parts = [s.store && "store sales", s.ads && "advertising", s.analytics && "website traffic", s.search && "Google Search results"].filter(
    (x): x is string => Boolean(x),
  );
  if (parts.length === 0) return "store sales and advertising";
  return parts.length === 1 ? parts[0] : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

interface Topic {
  title: string;
  text: string;
  icon: ReactNode;
  color: string;
  ready: boolean | null;
  importing?: boolean;
  /** Shown when the topic is not ready. */
  note: string;
}

// The texts name only figures the MCP tools return (backend mcp_service/tools.py).
function topics(s: AiSources): Topic[] {
  const web = s.analytics || s.search ? true : s.analytics === null || s.search === null ? null : false;
  const webText =
    s.analytics && !s.search
      ? "Website sessions, channels, landing pages and key events."
      : s.search && !s.analytics
        ? "Google Search clicks, queries and positions."
        : "Website sessions and channels, Google Search queries and positions.";
  return [
    {
      title: "Sales and revenue",
      text: "Net sales, orders, average order value and best-selling products.",
      icon: <IconBars size={22} />,
      color: "var(--c-revenue)",
      ready: s.store,
      importing: s.storeImporting,
      note: "Needs Shopify",
    },
    {
      title: "Customers",
      text: "New and returning customers, and returning customers' share of orders.",
      icon: <IconUsers size={22} />,
      color: "var(--c-attention)",
      ready: s.store,
      importing: s.storeImporting,
      note: "Needs Shopify",
    },
    {
      title: "Advertising",
      text: "Spend, ROAS, conversions, campaigns, keywords and search terms.",
      icon: <IconCampaigns size={22} />,
      color: "var(--c-conv)",
      ready: s.ads,
      note: "Needs an ad account",
    },
    {
      title: "Goals and insights",
      text: "Progress against your targets and what needs attention.",
      icon: <IconTarget size={22} />,
      color: "var(--c-growth)",
      ready: s.ads,
      note: "Needs an ad account",
    },
    {
      title: "SEO and traffic",
      text: webText,
      icon: <IconGlobe size={22} />,
      color: "var(--c-traffic)",
      ready: web,
      note: s.webEnabled ? "Needs GA4 / Search Console" : "Not available yet",
    },
  ];
}

export function AiConnections({ workspaceId, head, sources }: { workspaceId: string; head: ReactNode; sources: AiSources }) {
  const { full } = usePlan().plan;
  const [data, setData] = useState<Connections | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [copied, setCopied] = useState(false);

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
  const connected = active.length > 0;
  const ask = async (q: string) => {
    if (!q.trim()) return;
    await navigator.clipboard?.writeText(q.trim()).catch(() => undefined);
    setCopied(true);
    setTimeout(() => setCopied(false), 2500);
    window.open(`https://chatgpt.com/?q=${encodeURIComponent(q.trim())}`, "_blank", "noopener");
  };

  const revoke = async (c: AiConnection) => {
    await api.revokeAiConnection(c.id);
    await load();
  };

  if (!full) {
    return (
      <>
        {head}
        <div className="stack">
          <ProCard title="ChatGPT and Claude are part of Pro">
            With Pro you can ask ChatGPT or Claude about this workspace. On Free, ask questions in getmatics itself, on the Overview and Insights pages.
          </ProCard>
          {connected && (
            <section className="card" style={{ overflow: "hidden" }}>
              <div className="card-head">
                <h2>Connected apps</h2>
                <span className="xsmall muted">Paused until this workspace is on Pro</span>
              </div>
              {active.map((c) => (
                <ConnectionRow key={c.id} c={c} onRevoke={() => revoke(c)} />
              ))}
            </section>
          )}
        </div>
      </>
    );
  }

  return (
    <>
      {head}
      <div className="stack">
        <section className="hero-banner ai">
          <div className="grow">
            <h2 className="hero-title">
              Your <span style={{ color: "var(--accent)" }}>AI</span> business analyst
            </h2>
            <p className="ink-2">
              Ask ChatGPT or Claude about your {readableData(sources)} and get answers backed by this workspace&apos;s data. Read-only: the AI can never
              change your store or campaigns.
            </p>
            <div className="row wrap" style={{ marginTop: 14 }}>
              {connected ? (
                <Chip tone="good" dot>
                  {active.length} app{active.length === 1 ? "" : "s"} connected
                </Chip>
              ) : (
                <Chip>Not connected yet</Chip>
              )}
              <a className="btn btn-primary btn-sm" href={CLAUDE_LISTING_URL} target="_blank" rel="noopener noreferrer">
                Add to Claude <IconExternal />
              </a>
              <a className="btn btn-secondary btn-sm" href="#connect">
                {connected ? "Connect another app" : "How to connect"} <IconArrowRight />
              </a>
            </div>
          </div>
          <div className="hero-art" aria-hidden="true">
            <span className="hero-tile t1">
              <GoogleAdsMark size={26} />
            </span>
            <span className="hero-tile t2">
              <IconChat size={22} />
            </span>
            <span className="hero-tile t3">
              <IconCart size={22} />
            </span>
            <span className="hero-hub">
              <IconSpark size={24} />
            </span>
          </div>
        </section>

        <section className="card">
          <div className="card-pad stack" style={{ gap: 14 }}>
            <form
              className="ask-bar"
              onSubmit={(e) => {
                e.preventDefault();
                void ask(question);
              }}
            >
              <label className="ask-input">
                <IconSpark size={18} />
                <span className="sr-only">Your question</span>
                <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder={`Ask a question about your ${sources.store || !sources.ads ? "store sales" : "advertising"}…`} maxLength={500} />
              </label>
              <button className="btn btn-primary btn-lg" disabled={!question.trim()}>
                <IconSend /> Ask in ChatGPT
              </button>
            </form>
            <div className="row wrap" style={{ gap: 8 }}>
              <span className="small muted">Try asking:</span>
              {suggestedQuestions(sources).map((t) => (
                <button key={t.q} type="button" className="try-chip" onClick={() => setQuestion(t.q)}>
                  {t.icon}
                  {t.q}
                </button>
              ))}
            </div>
            <span className="xsmall muted">
              {copied
                ? "Question copied and ChatGPT opened in a new tab. If it isn't filled in, paste it there."
                : "Opens ChatGPT with your question. ChatGPT answers from this workspace's data once getmatics is connected to it (steps below)."}
            </span>
          </div>
        </section>

        <div className="topic-grid">
          {topics(sources).map((t) => (
            <div key={t.title} className={`topic ${t.ready === false ? "planned" : ""}`} style={{ ["--tint" as string]: t.color }}>
              <span className="pack-icon">{t.icon}</span>
              <strong>{t.title}</strong>
              <span className="small muted">{t.text}</span>
              {t.ready === false && <Chip>{t.note}</Chip>}
              {t.ready && (t.importing ? <Chip tone="warn">Importing history</Chip> : <Chip tone="good">Available</Chip>)}
            </div>
          ))}
        </div>

        <div className="grid-12">
          <div className="span-6">
            <section className="card" style={{ overflow: "hidden", height: "100%" }}>
              <div className="card-head">
                <h2>Connected apps</h2>
                <span className="xsmall muted">Apps that can read this workspace</span>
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
                <ConnectionRow key={c.id} c={c} onRevoke={() => revoke(c)} />
              ))}
              <div className="card-foot" style={{ justifyContent: "flex-start", gap: 20, flexWrap: "wrap" }}>
                <span className="row small muted">
                  <IconLock /> Read-only, one workspace per connection
                </span>
                <span className="row small muted">
                  <IconCheck /> Revoke here at any time
                </span>
              </div>
            </section>
          </div>
          <div className="span-6">
            <section className="card" id="connect" style={{ height: "100%", scrollMarginTop: 90 }}>
              <div className="card-head">
                <h2>Connect Claude or ChatGPT</h2>
                <span className="xsmall muted">About 2 minutes</span>
              </div>
              <div className="card-body stack" style={{ gap: 14 }}>
                <div className="row wrap" style={{ gap: 12 }}>
                  <ClaudeMark size={24} />
                  <div className="grow" style={{ minWidth: 180 }}>
                    <strong>Claude</strong>
                    <div className="small muted">Open getmatics in Claude&apos;s directory, connect it, sign in, pick this workspace and press Allow.</div>
                  </div>
                  <a className="btn btn-primary btn-sm" href={CLAUDE_LISTING_URL} target="_blank" rel="noopener noreferrer">
                    Add to Claude <IconExternal />
                  </a>
                </div>
                <div className="stack" style={{ gap: 10, borderTop: "1px solid var(--line)", paddingTop: 14 }}>
                  <strong>ChatGPT</strong>
                  <ol className="connect-steps">
                    <li>
                      In ChatGPT on the web, open <strong>Plugins</strong>, press <strong>+</strong> and choose <strong>Add custom MCP server</strong>.
                    </li>
                    <li>
                      Paste this address and choose OAuth sign-in:
                      <div style={{ marginTop: 8 }}>{data ? <CopyField value={data.mcp_url} /> : <Skeleton h={36} />}</div>
                    </li>
                    <li>Sign in to getmatics when asked, pick this workspace and press Allow.</li>
                  </ol>
                </div>
                <Note icon={<IconLink />}>
                  Until the getmatics plugin is listed in ChatGPT, adding a custom server needs a ChatGPT plan that allows it (Pro, Business, Enterprise or Edu). Any other app that
                  supports MCP with OAuth can connect with the same address.
                </Note>
              </div>
            </section>
          </div>
        </div>
      </div>
    </>
  );
}
