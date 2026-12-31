"use client";

import { useEffect, useState } from "react";
import { AuthError, AuthLayout, authPage, Submit, useAuthForm } from "@/components/Auth";
import { authPost, withNext } from "@/lib/auth";

export default authPage(function VerifyEmail({ next }) {
  const [email, setEmail] = useState<string | null>();
  const [code, setCode] = useState("");
  const [sent, setSent] = useState(false);
  const check = useAuthForm(next);
  const resend = useAuthForm(next);
  useEffect(() => {
    fetch("/auth/password/verify", { cache: "no-store" })
      .then((r) => r.json())
      .then((r) => setEmail(r.email ?? null))
      .catch(() => setEmail(null));
  }, []);
  if (email === undefined) return null;

  const signIn = <a href={withNext("/login/", next)}>Back to sign in</a>;
  if (email === null) {
    return (
      <AuthLayout title="Sign in again" lead="This page was open too long, or was opened in another browser. Sign in and we will send a new code.">
        <a className="btn btn-primary btn-lg btn-block" href={withNext("/login/", next)}>
          Sign in
        </a>
      </AuthLayout>
    );
  }
  const problem = check.problem ?? resend.problem;
  return (
    <AuthLayout
      title="Check your email"
      lead={
        <>
          Enter the code we sent to <b>{email}</b>.
        </>
      }
      foot={signIn}
    >
      {problem && <AuthError>{problem.message}</AuthError>}
      <form className="auth-fields" onSubmit={check.submit(() => authPost("verify", { code, next }))}>
        <div className="field">
          <label htmlFor="code">Code</label>
          <input
            className="input auth-code"
            id="code"
            name="code"
            inputMode="numeric"
            autoComplete="one-time-code"
            required
            maxLength={12}
            autoFocus
            value={code}
            onChange={(e) => setCode(e.target.value)}
          />
        </div>
        <Submit busy={check.busy}>Continue</Submit>
      </form>
      <form className="small muted" onSubmit={resend.submit(() => authPost("resend"), () => setSent(true))}>
        {sent ? (
          <span role="status">We sent a new code. Only the newest one works.</span>
        ) : (
          <>
            Nothing there? Check your spam folder, or{" "}
            <button className="auth-link" type="submit" disabled={resend.busy}>
              send a new code
            </button>
            .
          </>
        )}
      </form>
    </AuthLayout>
  );
});
