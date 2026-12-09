"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { handleError, useMe } from "@/lib/session";
import { workspaceHref } from "@/components/AppShell";
import { OnboardingLayout, StepTitle } from "@/components/Onboarding";
import { IconArrowRight } from "@/components/icons";

export default function CreateBusiness() {
  const { me } = useMe();
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const first = me?.first_name;
  const returning = (me?.organizations.length ?? 0) > 0;

  return (
    <OnboardingLayout me={me} step="business">
      <StepTitle eyebrow={first && !returning ? `Welcome, ${first}` : undefined} title="Name your business">
        This is the brand or store whose ads you want to follow. You can add more workspaces, such as
        another store or region, later.
      </StepTitle>
      <form
        className="card card-pad stack"
        style={{ gap: 18 }}
        onSubmit={async (e) => {
          e.preventDefault();
          if (!name.trim()) return;
          setBusy(true);
          setError(null);
          try {
            const org = await api.createOrganization(name.trim());
            window.location.href = workspaceHref(org.workspaces[0].id);
          } catch (err) {
            setError(handleError(err));
            setBusy(false);
          }
        }}
      >
        <div className="field">
          <label htmlFor="business">Business name</label>
          <input
            id="business"
            className="input"
            autoFocus
            autoComplete="organization"
            placeholder="e.g. Northwind Outdoor"
            maxLength={120}
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <span className="hint">Only you and the people you invite see this name.</span>
        </div>
        {error && <span className="error-text">{error}</span>}
        <div className="spread">
          {returning ? (
            <a className="btn btn-ghost" href="/app/?all=1">
              Cancel
            </a>
          ) : (
            <span />
          )}
          <button className="btn btn-primary btn-lg" disabled={busy || !name.trim()}>
            {busy ? "Creating…" : "Continue"} <IconArrowRight />
          </button>
        </div>
      </form>
    </OnboardingLayout>
  );
}
