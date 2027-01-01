"use client";

import { useEffect, useState } from "react";
import { AuthError, AuthLayout, authPage, PasswordField, Submit, useAuthForm } from "@/components/Auth";
import { authPost } from "@/lib/auth";

export default authPage(function ResetPassword({ query }) {
  const token = query.get("token") ?? "";
  const [password, setPassword] = useState("");
  const { busy, problem, submit } = useAuthForm(null);
  // The link is a key to the account: keep it out of the history and the address bar.
  useEffect(() => {
    window.history.replaceState(null, "", "/reset-password/");
  }, []);
  if (!token || problem?.code === "expired") {
    return (
      <AuthLayout title="This link no longer works" lead="It has expired, was already used, or is incomplete.">
        <a className="btn btn-primary btn-lg btn-block" href="/forgot-password/">
          Get a new link
        </a>
      </AuthLayout>
    );
  }
  return (
    <AuthLayout title="Choose a new password">
      {problem && <AuthError>{problem.message}</AuthError>}
      <form className="auth-fields" onSubmit={submit(() => authPost("reset", { token, password }))}>
        <PasswordField value={password} onChange={setPassword} fresh label="New password" />
        <Submit busy={busy}>Save and sign in</Submit>
      </form>
    </AuthLayout>
  );
});
