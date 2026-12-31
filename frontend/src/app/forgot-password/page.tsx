"use client";

import { useState } from "react";
import { AuthError, AuthLayout, authPage, EmailField, Submit, useAuthForm } from "@/components/Auth";
import { authPost, withNext } from "@/lib/auth";

export default authPage(function ForgotPassword({ next }) {
  const [email, setEmail] = useState("");
  const [sent, setSent] = useState(false);
  const { busy, problem, submit } = useAuthForm(next);
  const back = <a href={withNext("/login/", next)}>Back to sign in</a>;
  if (sent) {
    return (
      <AuthLayout
        title="Check your email"
        lead={
          <>
            If <b>{email}</b> has an account, a link to choose a new password is on its way. It works for a short time only, so use it soon.
          </>
        }
        foot={back}
      >
        <button className="btn btn-secondary btn-lg btn-block" type="button" onClick={() => setSent(false)}>
          Use another email
        </button>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout title="Reset your password" lead="We will email you a link to choose a new one." foot={back}>
      {problem && <AuthError>{problem.message}</AuthError>}
      <form className="auth-fields" onSubmit={submit(() => authPost("forgot", { email, next }), () => setSent(true))}>
        <EmailField value={email} onChange={setEmail} autoFocus />
        <Submit busy={busy}>Send link</Submit>
      </form>
    </AuthLayout>
  );
});
