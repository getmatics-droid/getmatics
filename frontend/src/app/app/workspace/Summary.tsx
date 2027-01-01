"use client";

/*
 * Intelligence summary: one short, page-specific read of the period (Overview = the
 * whole business, Advertising = the ad platforms, Sales = Shopify, Website = Google
 * Analytics and Search Console), with "Ask a
 * business question" underneath. With one ad platform picked, Overview and Advertising
 * summarise that platform only.
 *
 * Summaries come from the insights rules (metrics/summary.py), so they use the same
 * numbers and wording as Insights. Questions are answered in the app from this
 * workspace's data by getmatics AI insights (Gemini when the server has a key,
 * otherwise the built-in answers; website questions always get a built-in answer);
 * deeper questions go to Claude or ChatGPT through the getmatics connection.
 */

import Link from "next/link";
import { FormEvent, useEffect, useId, useRef, useState } from "react";
import { AdPlatform, api, AskAnswer, Credits, Insights, PLATFORM_LABEL, SummaryPage } from "@/lib/api";
import { fmtDay } from "@/lib/format";
import { handleError } from "@/lib/session";
import { IconArrowRight, IconArrowUp, IconClose, IconExternal, IconInfo, IconPlus, IconSend, IconSpark } from "@/components/icons";
import { Range, rangeLabel } from "@/components/RangePicker";
import { workspaceHref } from "@/components/AppShell";
import type { Tab } from "@/lib/modules";
import { useInsights } from "./Insights";
import { publishCredits } from "@/lib/credits";
import { usePlan } from "@/lib/plan";

const EXAMPLES: Record<SummaryPage, string[]> = {
  overview: ["What needs my attention this week?", "How did this month compare with last month?"],
  advertising: ["Which campaigns are wasting money?", "Which keywords should I investigate?"],
  sales: ["What are my best-selling products?", "What is my average order value?"],
  website: ["Where do my website visitors come from?", "Which landing pages perform best?"],
};

/** Loads insights itself unless the page already has them. */
export function IntelligenceSummary({
  workspaceId,
  page,
  range,
  account = "",
  platform = "",
  insights,
  plain = false,
  bodyOnly = false,
  hero = false,
}: {
  workspaceId: string;
  page: SummaryPage;
  range: Range;
  account?: string;
  /** "" all ad platforms, or "google_ads" / "meta_ads". */
  platform?: string;
  insights?: Insights | null;
  /** Words only: the page has its own question box and shows the figures in its cards. */
  plain?: boolean;
  /** The page already says the headline's figures. */
  bodyOnly?: boolean;
  /** The top of a page: the headline with the question box, without a card around it. */
  hero?: boolean;
}) {
  const own = useInsights(workspaceId, range, account, 0, insights !== undefined, platform);
  const data = insights !== undefined ? insights : own.data;
  // While another platform's figures load, never show the last ones under its name.
  const s = (data && (data.platform ?? "") === platform && data.summaries?.[page]) || null;
  // Only a problem figure is coloured: a healthy profit is not a warning because sales dipped.
  // Said once: only advertising has figures here that its cards do not show.
  const highlight = !plain && s?.highlight && (!hero || page === "advertising") ? s.highlight : null;
  const rows = plain || (hero && page !== "advertising") ? [] : (s?.rows ?? []);
  const highlightTone = !highlight ? "neutral" : highlight.label === "Spend at issue" ? (highlight.tone ?? s?.tone) : /^[-−]/.test(highlight.value) ? "bad" : "neutral";
  // Offered only when the store and Google Analytics can answer it.
  const why = page !== "advertising" && data?.questions?.find((q) => q.id === "sales_change_reason" && q.answer);
  const [asking, setAsking] = useState(false);
  const side = Boolean(s && (highlight || rows.length > 0));
  const askBox = <AskPanel workspaceId={workspaceId} page={page} range={range} account={account} suggest={why ? why.question : undefined} autoFocus={false} hero />;

  if (insights === undefined && own.error && !own.loading && !s) return null; // the page shows its own errors
  return (
    <section className={`${hero ? "intel-hero" : "card"} intel ${s ? `tone-${s.tone}` : ""}`} aria-labelledby={`intel-${page}`}>
      <div className="intel-grid">
        <div className="intel-main">
          <div className="intel-head">
            <h2 id={`intel-${page}`}>Intelligence summary</h2>
            <span className="small muted">
              {platform && `${PLATFORM_LABEL[platform as AdPlatform]} · `}
              {rangeLabel(range)}
            </span>
          </div>
          {!s ? (
            <div className="intel-skeleton" aria-busy="true" aria-label="Loading the summary">
              <span />
              <span />
              <span />
            </div>
          ) : (
            <>
              {!(bodyOnly && s.body) && <p className="intel-headline">{s.headline}</p>}
              {s.body && <p className="intel-body">{s.body}</p>}
              {s.notes.length > 0 && (
                <p className="intel-note xsmall muted">
                  <IconInfo size={13} /> {s.notes[0]}
                </p>
              )}
              {s.status === "needs_source" && s.action && (
                <Link className="btn btn-secondary btn-sm" href={workspaceHref(workspaceId, s.action.tab as Tab)}>
                  Open Integrations <IconArrowRight size={14} />
                </Link>
              )}
            </>
          )}
          {hero && side && askBox}
        </div>
        {hero && !side && askBox}
        {s && (highlight || rows.length > 0) && (
          <div className="intel-side">
            {highlight && (
              <div className={`intel-highlight tone-${highlightTone}`}>
                <span className="intel-highlight-label">{highlight.label}</span>
                <span className="intel-highlight-value tabular">{highlight.value}</span>
                <span className="intel-highlight-note">{highlight.note}</span>
              </div>
            )}
            {rows.length > 0 && (
              <ul className="intel-rows">
                {rows.map((r) => (
                  <li key={r.label}>
                    <Link href={workspaceHref(workspaceId, r.tab as Tab, platform && r.tab === "campaigns" ? `&platform=${platform}` : "")}>
                      <span className="truncate">{r.label}</span>
                      <strong className="tabular">{r.value}</strong>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}
      </div>
      {hero || plain ? null : asking ? (
        <AskPanel workspaceId={workspaceId} page={page} range={range} account={account} suggest={why ? why.question : undefined} onClose={() => setAsking(false)} />
      ) : (
        <button type="button" className="intel-ask" onClick={() => setAsking(true)}>
          <IconSpark size={16} />
          <span className="grow">Ask a business question</span>
          <span className="small muted hide-sm">getmatics AI insights</span>
        </button>
      )}
    </section>
  );
}

export function AskPanel({
  workspaceId,
  page,
  range,
  account = "",
  suggest,
  onClose,
  autoFocus = true,
  hero = false,
}: {
  workspaceId: string;
  page: SummaryPage | "insights";
  range: Range;
  account?: string;
  /** A question to offer first. */
  suggest?: string;
  onClose?: () => void;
  autoFocus?: boolean;
  /** The large box at the top of the Overview: examples stay behind the plus button. */
  hero?: boolean;
}) {
  const id = useId();
  const input = useRef<HTMLInputElement>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  const [ideas, setIdeas] = useState(!hero);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [answer, setAnswer] = useState<(AskAnswer & { question: string }) | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ai, setAi] = useState(false);
  const [credits, setCredits] = useState<Credits | null>(null);
  const { plan, billing } = usePlan();
  const left = credits && credits.weekly_left + credits.earned;

  useEffect(() => {
    if (autoFocus) input.current?.focus();
  }, [autoFocus]);
  useEffect(() => {
    let live = true;
    api
      .askStatus(workspaceId)
      .then((st) => {
        if (!live) return;
        setAi(st.ai);
        setCredits(st.credits ?? null);
        publishCredits(workspaceId, st.credits ?? null);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [workspaceId]);

  const send = async (text: string) => {
    const question = text.trim();
    if (question.length < 2 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const a = await api.ask(workspaceId, {
        question,
        page: page === "insights" ? "insights" : page,
        start: range.start,
        end: range.end,
        account: account ? [account] : undefined,
      });
      setAnswer({ ...a, question });
      setCredits(a.credits ?? null);
      publishCredits(workspaceId, a.credits ?? null);
    } catch (err) {
      setError(handleError(err, "Could not answer the question."));
    } finally {
      setBusy(false);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(q);
  };
  const openChatGpt = () => {
    const text = (answer?.question ?? q).trim();
    window.open(`https://chatgpt.com/?q=${encodeURIComponent(text)}`, "_blank", "noopener");
  };
  const examples = [...(suggest ? [suggest] : []), ...(page === "insights" ? EXAMPLES.advertising : EXAMPLES[page])];

  return (
    <div className={`ask-panel ${hero ? "ask-hero" : ""}`}>
      {hero ? (
        <form className="ask-hero-box" onSubmit={submit}>
          <label className="sr-only" htmlFor={id}>
            Ask getmatics AI a question about your business
          </label>
          <textarea
            id={id}
            ref={area}
            rows={2}
            value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                void send(q);
              }
            }}
            placeholder={left === 0 ? "You have used your credits for this week" : "Ask about your sales, ads or profit"}
            maxLength={500}
            disabled={busy || left === 0}
          />
          <div className="ask-hero-foot">
            <button type="button" className="ask-hero-plus" aria-expanded={ideas} aria-label="Example questions" title="Example questions" disabled={left === 0} onClick={() => setIdeas((v) => !v)}>
              <IconPlus size={20} />
            </button>
            <span className="small muted">getmatics AI insights</span>
            <button className="ask-hero-send" disabled={busy || left === 0 || q.trim().length < 2} aria-label="Ask" title="Ask">
              <IconArrowUp size={18} />
            </button>
          </div>
        </form>
      ) : (
      <form className="ask-panel-form" onSubmit={submit}>
        <label className="sr-only" htmlFor={id}>
          Your business question
        </label>
        <input
          id={id}
          ref={input}
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={`e.g. ${examples[0]}`}
          maxLength={500}
          disabled={busy || left === 0}
        />
        <button className="btn btn-primary icon-btn" disabled={busy || left === 0 || q.trim().length < 2} aria-label="Ask" title="Ask">
          <IconSend size={16} />
        </button>
        {onClose && (
          <button type="button" className="btn btn-ghost icon-btn" onClick={onClose} aria-label="Close" title="Close">
            <IconClose size={16} />
          </button>
        )}
      </form>
      )}
      {credits && (!hero || left === 0) && (
        <p className="xsmall muted ask-credits">
          {left === 0
            ? `You have used your credits. ${credits.weekly} new ones on ${fmtDay(credits.resets_on)}. `
            : `${left} credit${left === 1 ? "" : "s"} left${credits.earned ? "" : " this week"}. One question uses one credit. `}
          <Link href={billing}>{left === 0 ? "Get more" : "Plans and credits"}</Link>
        </p>
      )}
      {ideas && !answer && !busy && !error && left !== 0 && (
        <div className="ask-examples">
          {examples.map((e) => (
            <button
              key={e}
              type="button"
              className="chip"
              onClick={() => {
                setQ(e);
                void send(e);
              }}
            >
              {e}
            </button>
          ))}
        </div>
      )}
      <div aria-live="polite">
        {busy && <p className="small muted ask-thinking">Reading this workspace&apos;s data…</p>}
        {error && <p className="small bad-text">{error}</p>}
        {answer && !busy && <AnswerView a={answer} onAsk={(t) => { setQ(t); void send(t); }} />}
      </div>
      {ai && (!hero || ideas || q || answer) && (
        <p className="xsmall muted ask-privacy">
          getmatics AI insights answers from your question and this workspace&apos;s figures for the period (never Meta Ads,
          Google Analytics or Search Console data).{" "}
          <a href="/privacy/" target="_blank" rel="noopener">
            Privacy
          </a>
        </p>
      )}
      {plan.full && (!hero || answer) && <div className="ask-deeper xsmall muted">
        <span>For deeper questions, ask Claude or ChatGPT with the getmatics connection.</span>
        <span className="row" style={{ gap: 8 }}>
          <Link href={workspaceHref(workspaceId, "ai")}>Connect Claude</Link>
          <button type="button" className="link-btn" onClick={openChatGpt}>
            Open in ChatGPT <IconExternal size={12} />
          </button>
        </span>
      </div>}
    </div>
  );
}

function AnswerView({ a, onAsk }: { a: AskAnswer & { question: string }; onAsk: (q: string) => void }) {
  const { full } = usePlan().plan;
  const period = a.period ? `${fmtDay(a.period.start)} – ${fmtDay(a.period.end, true)}` : null;
  return (
    <div className="ask-answer">
      <div className="ask-q small muted">{a.question}</div>
      {a.answer ? (
        <>
          <p className="ask-a">{a.answer}</p>
          {a.details.length > 0 && (
            <ul className="ask-details">
              {a.details.slice(0, 4).map((d) => (
                <li key={d.label}>
                  <span className="muted">{d.label}</span> <strong className="tabular">{d.value}</strong>
                </li>
              ))}
            </ul>
          )}
          <div className="xsmall muted">
            {a.source === "ai" ? "getmatics AI insights, from this workspace's figures" : `Built-in answer to “${a.matched_question}”`}
            {period ? ` · ${period}` : ""}
            {a.source === "ai" ? " · Check important figures on the page." : ""}
          </div>
        </>
      ) : (
        <>
          <p className="ask-a">
            getmatics can&apos;t answer that here yet{a.credits ? ", so it used no credit" : ""}. Try one of these{full ? ", or ask Claude or ChatGPT with the getmatics connection for a deeper look" : ""}.
          </p>
          <div className="ask-examples">
            {[...a.related.map((r) => r.question), ...(a.suggestions ?? [])]
              .filter((x, i, all) => all.indexOf(x) === i)
              .slice(0, 4)
              .map((x) => (
                <button key={x} type="button" className="chip" onClick={() => onAsk(x)}>
                  {x}
                </button>
              ))}
          </div>
        </>
      )}
      {a.notes.map((n) => (
        <div key={n} className="xsmall muted">
          {n}
        </div>
      ))}
    </div>
  );
}
