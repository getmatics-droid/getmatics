"use client";

/*
 * getmatics AI: a conversation about this workspace's data. Each question uses the period
 * and account picked at the top of the page, through the same endpoint as "Ask a business
 * question", so it uses the same credits. Chats are kept in this browser only (lib/chats).
 */

import Link from "next/link";
import { FormEvent, Fragment, KeyboardEvent, ReactNode, useEffect, useRef, useState } from "react";
import { api, AskAnswer, Credits } from "@/lib/api";
import { Chat as SavedChat, chatKey, loadChats, saveChats } from "@/lib/chats";
import { ago, fmtDay } from "@/lib/format";
import { handleError } from "@/lib/session";
import { publishCredits } from "@/lib/credits";
import { usePlan } from "@/lib/plan";
import { workspaceHref } from "@/components/AppShell";
import { IconClose, IconPlus, IconSend, IconSpark } from "@/components/icons";
import { Range, rangeLabel } from "@/components/RangePicker";
import { Note } from "@/components/ui";

const MAX_QUESTION = 500;
const HISTORY = 6; // earlier questions sent along, as the server allows

const ADS_STARTERS = ["What needs my attention this week?", "Which campaigns are wasting money?", "Where should I put more budget?", "Which keywords should I investigate?"];
const STORE_STARTERS = ["What needs my attention this week?", "Which campaigns are wasting money?", "What are my best-selling products?", "How did this month compare with last month?"];

/** **bold** inside a line. */
function inline(text: string): ReactNode[] {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : <Fragment key={i}>{part}</Fragment>));
}

/** The little formatting answers use: paragraphs, bullet or numbered lists and bold. Never HTML. */
function AnswerText({ text }: { text: string }) {
  const blocks: { kind: "p" | "ul" | "ol"; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    const bullet = line.match(/^\s*[-*•]\s+(.*)$/);
    const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
    const kind = bullet ? "ul" : numbered ? "ol" : "p";
    const content = (bullet ?? numbered)?.[1] ?? line.replace(/^#+\s*/, "").trim();
    if (!content) continue;
    const last = blocks[blocks.length - 1];
    if (last && kind !== "p" && last.kind === kind) last.lines.push(content);
    else blocks.push({ kind, lines: [content] });
  }
  return (
    <>
      {blocks.map((b, i) => {
        if (b.kind === "p") return <p key={i}>{inline(b.lines[0])}</p>;
        const List = b.kind;
        return (
          <List key={i}>
            {b.lines.map((l, j) => (
              <li key={j}>{inline(l)}</li>
            ))}
          </List>
        );
      })}
    </>
  );
}

function Answer({ a, account, last, onAsk }: { a: AskAnswer; account: string; last: boolean; onAsk: (q: string) => void }) {
  const next = [...a.related.map((r) => r.question), ...(a.suggestions ?? [])].filter((q, i, all) => q !== a.matched_question && all.indexOf(q) === i).slice(0, 4);
  return (
    <div className="chat-answer">
      {a.answer ? <AnswerText text={a.answer} /> : <p>getmatics can&apos;t answer that from this workspace&apos;s data yet{a.credits ? ", so it used no credit" : ""}. {next.length > 0 && last ? "Try one of these:" : ""}</p>}
      {a.details.length > 0 && (
        <ul className="ask-details">
          {a.details.slice(0, 4).map((d) => (
            <li key={d.label}>
              <span className="muted">{d.label}</span> <strong className="tabular">{d.value}</strong>
            </li>
          ))}
        </ul>
      )}
      {a.notes.map((n) => (
        <div key={n} className="xsmall muted">
          {n}
        </div>
      ))}
      <div className="xsmall muted">
        {[a.answer && a.source === "built_in" ? "Built-in answer" : null, a.period && `${fmtDay(a.period.start)} – ${fmtDay(a.period.end, true)}`, account].filter(Boolean).join(" · ")}
      </div>
      {last && next.length > 0 && (
        <div className="ask-examples">
          {next.map((q) => (
            <button key={q} type="button" className="chip" onClick={() => onAsk(q)}>
              {q}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function Chat({
  userId,
  workspaceId,
  range,
  account,
  accountName,
  hasStore,
  canConnectAi,
  head,
}: {
  userId: string;
  workspaceId: string;
  range: Range;
  account: string;
  accountName: string;
  hasStore: boolean;
  canConnectAi: boolean;
  head: ReactNode;
}) {
  const key = chatKey(userId, workspaceId);
  const [chats, setChats] = useState<SavedChat[]>(() => loadChats(key) ?? []);
  const [openId, setOpenId] = useState<string | null>(() => chats[0]?.id ?? null);
  const [text, setText] = useState("");
  const [pending, setPending] = useState<{ chatId: string; question: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ai, setAi] = useState<boolean | null>(null);
  const [left, setLeft] = useState<number | null>(null);
  const [credits, setCredits] = useState<Credits | null>(null);
  const { plan, billing } = usePlan();
  const creditsLeft = credits && credits.weekly_left + credits.earned;
  const out = creditsLeft === 0;
  const input = useRef<HTMLTextAreaElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const open = chats.find((c) => c.id === openId);
  const turns = open?.turns ?? [];
  const waiting = pending && pending.chatId === openId ? pending.question : null;

  useEffect(() => {
    api
      .askStatus(workspaceId)
      .then((s) => {
        setAi(s.ai);
        setLeft(s.remaining_today);
        setCredits(s.credits ?? null);
      publishCredits(workspaceId, s.credits ?? null);
      })
      .catch(() => undefined);
    // Not on touch screens: the keyboard would cover the page.
    if (window.matchMedia("(pointer: fine)").matches) input.current?.focus();
  }, [workspaceId]);

  // Show the start of a new answer, not its end.
  useEffect(() => {
    const items = log.current?.querySelectorAll<HTMLElement>(".chat-turn");
    const last = items?.[items.length - 1];
    if (log.current && last) log.current.scrollTop = last.offsetTop - 12;
  }, [openId, turns.length, waiting]);

  // Another tab may have written since: change the saved list, not this tab's copy.
  const update = (change: (list: SavedChat[]) => SavedChat[]) => setChats((mine) => saveChats(key, change(loadChats(key) ?? mine)));

  const send = async (raw: string) => {
    const question = raw.trim();
    if (question.length < 2 || pending || out) return;
    const chatId = openId ?? crypto.randomUUID();
    setOpenId(chatId);
    setPending({ chatId, question });
    setText("");
    setError(null);
    try {
      const answer = await api.ask(workspaceId, {
        question,
        page: "chat",
        start: range.start,
        end: range.end,
        account: account ? [account] : undefined,
        history: turns
          .filter((t) => t.answer.source === "ai" && t.answer.answer)
          .slice(-HISTORY)
          .map((t) => ({ question: t.question, answer: t.answer.answer!, source: "ai" as const })),
      });
      setLeft(answer.remaining_today);
      setCredits(answer.credits ?? null);
      publishCredits(workspaceId, answer.credits ?? null);
      const turn = { question, answer, account: accountName };
      update((list) => {
        const now = Date.now();
        return list.some((c) => c.id === chatId)
          ? list.map((c) => (c.id === chatId ? { ...c, updated: now, turns: [...c.turns, turn] } : c))
          : [{ id: chatId, updated: now, turns: [turn] }, ...list];
      });
    } catch (err) {
      setError(handleError(err, "Could not answer the question."));
      setText((typed) => typed || question);
    } finally {
      setPending(null);
    }
  };

  const show = (id: string | null) => {
    setOpenId(id);
    setError(null);
    input.current?.focus();
  };
  const remove = (id: string) => {
    update((list) => list.filter((c) => c.id !== id));
    if (id === openId) setOpenId(null);
  };
  const onKey = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send(text);
    }
  };
  const submit = (e: FormEvent) => {
    e.preventDefault();
    void send(text);
  };

  return (
    <>
      {head}
      <div className="chat">
        <section className="card chat-main" aria-label="Chat with getmatics AI">
          <div className="chat-log" ref={log} role="log" aria-live="polite" tabIndex={0}>
            {turns.length === 0 && !waiting ? (
              <div className="chat-empty">
                <span className="intel-icon" aria-hidden="true">
                  <IconSpark size={20} />
                </span>
                <h2>What do you want to know?</h2>
                <p className="muted">Answers use this workspace&apos;s figures for the period picked above.</p>
                <div className="chat-starters">
                  {(hasStore ? STORE_STARTERS : ADS_STARTERS).map((q) => (
                    <button key={q} type="button" onClick={() => void send(q)} disabled={!!pending || out}>
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <>
                {turns.map((t, i) => (
                  <div className="chat-turn" key={i}>
                    <p className="chat-question">{t.question}</p>
                    <Answer a={t.answer} account={t.account} last={i === turns.length - 1 && !waiting && !out} onAsk={(q) => void send(q)} />
                  </div>
                ))}
                {waiting && (
                  <div className="chat-turn">
                    <p className="chat-question">{waiting}</p>
                    <p className="chat-answer muted">Reading this workspace&apos;s data…</p>
                  </div>
                )}
              </>
            )}
          </div>
          <form className="chat-form" onSubmit={submit}>
            {error && (
              <p className="small bad-text" role="alert">
                {error}
              </p>
            )}
            {out && credits && (
              <Note tone="neutral" title="You have used your credits" action={<Link className="btn btn-primary btn-sm" href={billing}>Get more</Link>}>
                {credits.weekly} new ones on {fmtDay(credits.resets_on)}. Pro includes more questions every day.
              </Note>
            )}
            <div className="chat-box">
              <label className="sr-only" htmlFor="chat-input">
                Your question
              </label>
              <textarea id="chat-input" ref={input} rows={2} value={text} maxLength={MAX_QUESTION} onChange={(e) => setText(e.target.value)} onKeyDown={onKey} disabled={out} placeholder={turns.length ? "Ask a follow-up question" : "Ask about your ads, sales or goals"} />
              <button className="btn btn-primary icon-btn" disabled={!!pending || out || text.trim().length < 2} aria-label="Send" title="Send">
                <IconSend size={16} />
              </button>
            </div>
            <div className="chat-foot xsmall muted">
              <span>
                {rangeLabel(range)}
                {accountName ? ` · ${accountName}` : ""}
                {credits
                  ? ` · ${creditsLeft} credit${creditsLeft === 1 ? "" : "s"} left. One question uses one credit.`
                  : left !== null
                    ? ` · ${left} AI answer${left === 1 ? "" : "s"} left today`
                    : ""}
              </span>
              <span>
                {ai ? "AI can make mistakes, so check important figures. Meta Ads, Google Analytics and Search Console data is never sent to the AI. " : ""}
                <a href="/privacy/" target="_blank" rel="noopener">
                  Privacy
                </a>
              </span>
            </div>
          </form>
        </section>

        <aside className="chat-side" aria-label="Recent chats">
          <button type="button" className="btn btn-secondary" onClick={() => show(null)} disabled={!openId}>
            <IconPlus /> New chat
          </button>
          {chats.length > 0 && (
            <div>
              <h2>Recent chats</h2>
              <ul>
                {chats.map((c) => (
                  <li key={c.id} className={c.id === openId ? "on" : ""}>
                    <button type="button" className="chat-open" onClick={() => show(c.id)} aria-current={c.id === openId ? "true" : undefined}>
                      <span className="truncate">{c.turns[0].question}</span>
                      <span className="xsmall muted">{ago(new Date(c.updated).toISOString())}</span>
                    </button>
                    <button type="button" className="btn btn-ghost btn-sm icon-btn" onClick={() => remove(c.id)} aria-label={`Delete chat: ${c.turns[0].question}`} title="Delete chat">
                      <IconClose size={14} />
                    </button>
                  </li>
                ))}
              </ul>
              <p className="xsmall muted">Kept in this browser only, and deleted when you sign out.</p>
            </div>
          )}
          {canConnectAi && plan.full && (
            <p className="xsmall muted">
              For any period, ad group or product, <Link href={workspaceHref(workspaceId, "ai")}>connect ChatGPT or Claude</Link>.
            </p>
          )}
        </aside>
      </div>
    </>
  );
}
