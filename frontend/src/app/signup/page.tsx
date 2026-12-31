"use client";

import { useState } from "react";
import { AuthError, AuthLayout, authPage, EmailField, GoogleButton, PasswordField, purpose, Submit, useAuthForm, useSignedOut } from "@/components/Auth";
import { authPost, withNext } from "@/lib/auth";

export default authPage(function SignUp({ next }) {
  const ready = useSignedOut(next);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, problem, submit } = useAuthForm(next);
  if (!ready) return null;
  const why = purpose(next);
  return (
    <AuthLayout
      title="Create your account"
      lead={why ? `Create an account ${why}.` : "Then connect your store and ad accounts. We only read your data."}
      foot={
        <>
          Already have an account? <a href={withNext("/login/", next)}>Sign in</a>
        </>
      }
    >
      {problem && (
        <AuthError>
          {problem.message}{" "}
          {problem.code === "exists" && (
            <>
              <a href={withNext("/login/", next)}>Sign in</a>, or <a href={withNext("/forgot-password/", next)}>set a new password</a>.
            </>
          )}
        </AuthError>
      )}
      <div className="auth-ways">
        <GoogleButton next={next} />
        <form className="auth-fields" onSubmit={submit(() => authPost("signup", { name, email, password, next }))}>
          <div className="field">
            <label htmlFor="name">Your name</label>
            <input className="input" id="name" name="name" autoComplete="name" required maxLength={120} autoFocus value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <EmailField value={email} onChange={setEmail} />
          <PasswordField value={password} onChange={setPassword} fresh />
          <Submit busy={busy}>Create account</Submit>
        </form>
        <p className="hint">
          By creating an account you agree to the <a href="/terms/">Terms</a> and <a href="/privacy/">Privacy Policy</a>.
        </p>
      </div>
    </AuthLayout>
  );
});
