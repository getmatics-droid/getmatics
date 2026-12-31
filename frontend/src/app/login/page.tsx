"use client";

import { useState } from "react";
import { AuthError, AuthLayout, authPage, EmailField, GoogleButton, PasswordField, purpose, Submit, useAuthForm, useSignedOut } from "@/components/Auth";
import { authPost, withNext } from "@/lib/auth";

const ERRORS: Record<string, string> = {
  cancelled: "Google sign-in was cancelled.",
  expired: "That sign-in took too long. Please try again.",
  failed: "Google sign-in did not work. Try again, or use your email and password.",
};

export default authPage(function Login({ query, next }) {
  const ready = useSignedOut(next);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, problem, submit } = useAuthForm(next);
  if (!ready) return null;
  const why = purpose(next);
  const earlier = ERRORS[query.get("error") ?? ""];
  return (
    <AuthLayout
      title="Sign in"
      lead={query.get("notice") === "reset" ? "Your password is changed. Sign in with the new one." : why ? `Sign in ${why}.` : undefined}
      foot={
        <>
          New to getmatics? <a href={withNext("/signup/", next)}>Create an account</a>
        </>
      }
    >
      {problem ? (
        <AuthError>
          {problem.message} {problem.code === "reset" && <a href={withNext("/forgot-password/", next)}>Reset password</a>}
        </AuthError>
      ) : (
        earlier && <AuthError>{earlier}</AuthError>
      )}
      <div className="auth-ways">
        <GoogleButton next={next} />
        <form className="auth-fields" onSubmit={submit(() => authPost("login", { email, password, next }))}>
          <EmailField value={email} onChange={setEmail} autoFocus />
          <PasswordField value={password} onChange={setPassword} aside={<a href={withNext("/forgot-password/", next)}>Forgot password?</a>} />
          <Submit busy={busy}>Sign in</Submit>
        </form>
      </div>
    </AuthLayout>
  );
});
