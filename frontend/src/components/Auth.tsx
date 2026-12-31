"use client";

/*
 * The shared parts of our own sign-in pages (/login/, /signup/, /verify-email/,
 * /forgot-password/, /reset-password/). The server side is backend auth/password.py.
 */

import { useSearchParams } from "next/navigation";
import { FormEvent, ReactNode, Suspense, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { AuthAnswer, AuthProblem, withNext } from "@/lib/auth";
import { IconAlert, IconArrowRight, IconEye, IconEyeOff, IconGoogle, Logo } from "./icons";
import { LegalFooter } from "./Legal";

/** Drawn like the Overview, with the sample figures the website uses. */
function Picture() {
  return (
    <aside className="auth-side" aria-hidden="true">
      <div className="auth-picture">
        <p className="auth-headline">
          You kept <b>$18,184</b> from $48,293 of sales
        </p>
        <div className="auth-tiles">
          <div>
            <span>Product cost</span>
            <b>$18,400</b>
          </div>
          <div className="is-spend">
            <span>Ad spend</span>
            <b>$11,709</b>
          </div>
          <div className="is-profit">
            <span>Profit margin</span>
            <b>37.7%</b>
          </div>
        </div>
        <div className="auth-split">
          <i style={{ width: "38.1%" }} />
          <i className="is-spend" style={{ width: "24.2%" }} />
          <i className="is-profit" style={{ width: "37.7%" }} />
        </div>
        <p className="auth-note">Sample store, last 30 days</p>
      </div>
    </aside>
  );
}

export function AuthLayout({ title, lead, children, foot }: { title: string; lead?: ReactNode; children: ReactNode; foot?: ReactNode }) {
  return (
    <div className="auth">
      <main className="auth-main">
        <a className="brand" href="https://getmatics.com/" aria-label="getmatics">
          <Logo />
        </a>
        <div className="auth-form">
          <div className="auth-title">
            <h1>{title}</h1>
            {lead && <p>{lead}</p>}
          </div>
          {children}
          {foot && <p className="auth-foot">{foot}</p>}
        </div>
        <LegalFooter />
      </main>
      <Picture />
    </div>
  );
}

/** The website's "Add to Claude or ChatGPT" button leads here (app/app/page.tsx). */
const AI_CONNECTIONS = "/app/?to=ai";

/** What someone was doing when they were asked to sign in, if the page can say it. */
export function purpose(next: string | null): string | null {
  if (next?.startsWith("/oauth/authorize") || next === AI_CONNECTIONS) return "to connect your AI assistant";
  if (next?.startsWith("/app/invite/")) return "to accept your invitation";
  if (next?.startsWith("/app/shopify/")) return "to connect your Shopify store";
  return null;
}

/** Someone who is already signed in goes straight on. False until we know. */
export function useSignedOut(next: string | null): boolean {
  const [out, setOut] = useState(false);
  useEffect(() => {
    api
      .me()
      .then(() => window.location.replace(withNext("/auth/continue", next)))
      .catch(() => setOut(true));
  }, [next]);
  return out;
}

/** Runs a form's call, holds its error, and follows the answer to the next page. */
export function useAuthForm(next: string | null) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<AuthProblem | null>(null);
  const submit = (call: () => Promise<AuthAnswer>, done?: (answer: AuthAnswer) => void) => async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setProblem(null);
    try {
      const answer = await call();
      if (answer.verify) return window.location.assign(withNext("/verify-email/", next));
      if (answer.redirect) return window.location.assign(answer.redirect); // stays busy until the page changes
      done?.(answer);
    } catch (err) {
      setProblem(err instanceof AuthProblem ? err : new AuthProblem("Something went wrong. Please try again.", ""));
    }
    setBusy(false);
  };
  return { busy, problem, submit };
}

export function AuthError({ children }: { children: ReactNode }) {
  return (
    <div className="auth-error" role="alert">
      <IconAlert />
      <span>{children}</span>
    </div>
  );
}

export function Submit({ busy, children }: { busy: boolean; children: ReactNode }) {
  return (
    <button className="btn btn-primary btn-lg btn-block" type="submit" disabled={busy}>
      {busy ? "One moment…" : children} {!busy && <IconArrowRight />}
    </button>
  );
}

export function GoogleButton({ next }: { next: string | null }) {
  return (
    <>
      <a className="google-btn btn-block" href={withNext("/auth/google", next)}>
        <IconGoogle /> Continue with Google
      </a>
      <div className="auth-or">
        <span>or</span>
      </div>
    </>
  );
}

export function EmailField({ value, onChange, autoFocus = false }: { value: string; onChange: (v: string) => void; autoFocus?: boolean }) {
  return (
    <div className="field">
      <label htmlFor="email">Email</label>
      <input
        className="input"
        id="email"
        name="email"
        type="email"
        autoComplete="username"
        autoCapitalize="off"
        spellCheck={false}
        required
        autoFocus={autoFocus}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </div>
  );
}

export function PasswordField({
  value,
  onChange,
  fresh = false,
  label = "Password",
  aside,
}: {
  value: string;
  onChange: (v: string) => void;
  /** A new password: say the rule and let password managers suggest one. */
  fresh?: boolean;
  label?: string;
  aside?: ReactNode;
}) {
  const [shown, setShown] = useState(false);
  return (
    <div className="field">
      <div className="spread">
        <label htmlFor="password">{label}</label>
        {aside}
      </div>
      <div className="auth-password">
        <input
          className="input"
          id="password"
          name="password"
          type={shown ? "text" : "password"}
          autoComplete={fresh ? "new-password" : "current-password"}
          autoCapitalize="off"
          spellCheck={false}
          required
          minLength={fresh ? 10 : undefined}
          aria-describedby={fresh ? "password-hint" : undefined}
          value={value}
          onChange={(e) => onChange(e.target.value)}
        />
        <button type="button" onClick={() => setShown(!shown)} aria-label={shown ? "Hide password" : "Show password"} aria-pressed={shown}>
          {shown ? <IconEyeOff size={18} /> : <IconEye size={18} />}
        </button>
      </div>
      {fresh && (
        <span className="hint" id="password-hint">
          At least 10 characters. A few unrelated words work well.
        </span>
      )}
    </div>
  );
}

/** Pages read the address (?next=, ?token=), which a static page only knows in the browser. */
export function authPage(Inner: (props: { query: URLSearchParams; next: string | null }) => ReactNode) {
  function WithQuery() {
    const params = useSearchParams();
    const [query] = useState(() => new URLSearchParams(params.toString())); // kept if the page cleans its address
    return <Inner query={query} next={query.get("next")} />;
  }
  return function Page() {
    return (
      <Suspense fallback={null}>
        <WithQuery />
      </Suspense>
    );
  };
}
