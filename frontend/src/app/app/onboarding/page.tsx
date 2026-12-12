"use client";

/*
 * Onboarding v2: account type -> business profile -> goals -> connect Google Ads
 * (in the workspace) -> choose accounts -> import. Only a name is required; every
 * other answer can be skipped and edited later in Settings.
 */

import { FormEvent, Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { AccountType, api, Objective, Organization } from "@/lib/api";
import { handleError, useMe } from "@/lib/session";
import { FullPageLoading, workspaceHref } from "@/components/AppShell";
import { OnboardingLayout, StepTitle } from "@/components/Onboarding";
import { browserTimeZone, fromForm, ProfileFields, ProfileForm, toForm } from "@/components/ProfileFields";
import { IconArrowRight, IconBuilding, IconCampaigns } from "@/components/icons";

type Step = "type" | "business" | "goals";

const OBJECTIVES: { id: Objective; label: string; hint: string }[] = [
  { id: "sales", label: "Online sales", hint: "Judge by return on ad spend (ROAS)" },
  { id: "leads", label: "Leads or calls", hint: "Judge by cost per lead" },
  { id: "traffic", label: "Website traffic", hint: "Judge by cost per click" },
  { id: "awareness", label: "Awareness", hint: "Judge by reach and impressions" },
];

const num = (v: string) => (v.trim() === "" ? null : Number(v));

function TypeStep({ value, onPick }: { value: AccountType | null; onPick: (t: AccountType) => void }) {
  return (
    <div className="type-cards">
      <button type="button" className="type-card" aria-pressed={value === "business"} onClick={() => onPick("business")}>
        <span className="icon-sq accent">
          <IconCampaigns size={18} />
        </span>
        <strong>My own business</strong>
        <span className="small muted">See how your marketing performs. Add more brands or stores later.</span>
      </button>
      <button type="button" className="type-card" aria-pressed={value === "agency"} onClick={() => onPick("agency")}>
        <span className="icon-sq accent">
          <IconBuilding size={18} />
        </span>
        <strong>I manage clients</strong>
        <span className="small muted">An agency or freelancer: one workspace per client, each kept separate.</span>
      </button>
    </div>
  );
}

function Onboarding() {
  const { me } = useMe();
  const params = useSearchParams();
  const resumeOrg = params.get("org");
  const [step, setStep] = useState<Step>(resumeOrg ? "goals" : "type");
  const [type, setType] = useState<AccountType | null>(null);
  const [orgName, setOrgName] = useState("");
  const [clientName, setClientName] = useState("");
  const [profile, setProfile] = useState<ProfileForm>(() => toForm({}));
  const [org, setOrg] = useState<Organization | null>(null);
  const [objective, setObjective] = useState<Objective | "">("");
  const [goals, setGoals] = useState({ target_roas: "", target_cpa: "", monthly_budget: "" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setProfile((p) => (p.time_zone ? p : { ...p, time_zone: browserTimeZone() ?? "" }));
  }, []);
  useEffect(() => {
    if (!me || !resumeOrg) return;
    const found = me.organizations.find((o) => o.id === resumeOrg);
    if (found) setOrg(found);
  }, [me, resumeOrg]);

  const agency = type === "agency" || org?.account_type === "agency";
  const returning = (me?.organizations.length ?? 0) > 0 && !resumeOrg;
  const first = me?.first_name;
  const workspace = org?.workspaces[0];
  const currency = workspace?.currency ?? (profile.currency || null);

  const finish = async (o: Organization) => {
    await api.updateOrganization(o.id, { onboarding_complete: true });
    window.location.href = workspaceHref(o.workspaces[0].id);
  };

  const createOrg = async (e: FormEvent) => {
    e.preventDefault();
    if (!orgName.trim() || (agency && !clientName.trim())) return;
    setBusy(true);
    setError(null);
    try {
      const created = await api.createOrganization(orgName.trim(), {
        account_type: type ?? "business",
        workspace_name: agency ? clientName.trim() : undefined,
        profile: fromForm(profile),
        onboarding_complete: false,
      });
      setOrg(created);
      setStep("goals");
      window.history.replaceState(null, "", `/app/onboarding/?org=${created.id}`);
    } catch (err) {
      setError(handleError(err));
    } finally {
      setBusy(false);
    }
  };

  const saveGoals = async (e: FormEvent) => {
    e.preventDefault();
    if (!org || !workspace) return;
    setBusy(true);
    setError(null);
    try {
      const money = num(goals.target_cpa) !== null || num(goals.monthly_budget) !== null;
      if (objective || num(goals.target_roas) !== null || money) {
        await api.saveTargets(workspace.id, {
          objective: (objective || "not_set") as Objective,
          target_roas: num(goals.target_roas),
          target_cpa: num(goals.target_cpa),
          monthly_budget: num(goals.monthly_budget),
          min_conversions: 15,
          currency: currency,
        });
      }
      await finish(org);
    } catch (err) {
      setError(handleError(err));
      setBusy(false);
    }
  };

  if (resumeOrg && !org) return <FullPageLoading />;

  return (
    <OnboardingLayout me={me} step={step}>
      {step === "type" && (
        <>
          <StepTitle eyebrow={first && !returning ? `Welcome, ${first}` : undefined} title="How will you use getmatics?">
            This sets up your workspaces and the words we use. You can change it later in Settings.
          </StepTitle>
          <TypeStep value={type} onPick={setType} />
          <div className="spread">
            {returning ? (
              <a className="btn btn-ghost" href="/app/?all=1">
                Cancel
              </a>
            ) : (
              <span />
            )}
            <button className="btn btn-primary btn-lg" disabled={!type} onClick={() => setStep("business")}>
              Continue <IconArrowRight />
            </button>
          </div>
        </>
      )}

      {step === "business" && (
        <>
          <StepTitle title={agency ? "Your agency and first client" : "About your business"}>
            {agency
              ? "Each client gets its own workspace with its own data, goals and people. Start with one; add the rest later."
              : "Only the name is required. The rest helps us show the right metrics, and you can fill it in later."}
          </StepTitle>
          <form className="card card-pad stack" style={{ gap: 18 }} onSubmit={createOrg}>
            <div className="profile-grid">
              <div className="field">
                <label htmlFor="org-name">{agency ? "Agency name" : "Business name"}</label>
                <input
                  id="org-name"
                  className="input"
                  autoFocus
                  autoComplete="organization"
                  placeholder={agency ? "e.g. Bright Ads Studio" : "e.g. Northwind Outdoor"}
                  maxLength={120}
                  value={orgName}
                  onChange={(e) => setOrgName(e.target.value)}
                />
              </div>
              {agency && (
                <div className="field">
                  <label htmlFor="client-name">First client</label>
                  <input
                    id="client-name"
                    className="input"
                    placeholder="e.g. Northwind Outdoor"
                    maxLength={120}
                    value={clientName}
                    onChange={(e) => setClientName(e.target.value)}
                  />
                </div>
              )}
            </div>
            <div className="stack" style={{ gap: 8 }}>
              <h2 className="small" style={{ fontWeight: 600 }}>
                {agency ? "About this client" : "Profile"} <span className="muted" style={{ fontWeight: 400 }}>· optional</span>
              </h2>
              <ProfileFields value={profile} onChange={setProfile} idPrefix="onb" />
            </div>
            {error && <span className="error-text">{error}</span>}
            <div className="spread">
              <button type="button" className="btn btn-ghost" onClick={() => setStep("type")}>
                Back
              </button>
              <button className="btn btn-primary btn-lg" disabled={busy || !orgName.trim() || (agency && !clientName.trim())}>
                {busy ? "Creating…" : "Continue"} <IconArrowRight />
              </button>
            </div>
          </form>
        </>
      )}

      {step === "goals" && org && (
        <>
          <StepTitle eyebrow={workspace?.name} title="What should the ads achieve?">
            Insights judge campaigns against these goals. Skip it and they compare campaigns with the account&apos;s
            own average; set goals later in Settings.
          </StepTitle>
          <form className="card card-pad stack" style={{ gap: 18 }} onSubmit={saveGoals}>
            <div className="type-cards">
              {OBJECTIVES.map((o) => (
                <button key={o.id} type="button" className="type-card" aria-pressed={objective === o.id} onClick={() => setObjective(objective === o.id ? "" : o.id)}>
                  <strong>{o.label}</strong>
                  <span className="small muted">{o.hint}</span>
                </button>
              ))}
            </div>
            <div className="profile-grid">
              <div className="field">
                <label htmlFor="g-roas">Target ROAS (e.g. 4 = 4×)</label>
                <input id="g-roas" className="input" type="number" min="0" step="0.01" placeholder="Not set" value={goals.target_roas} onChange={(e) => setGoals({ ...goals, target_roas: e.target.value })} />
              </div>
              <div className="field">
                <label htmlFor="g-cpa">Target cost per conversion{currency ? ` (${currency})` : ""}</label>
                <input id="g-cpa" className="input" type="number" min="0" step="0.01" placeholder="Not set" value={goals.target_cpa} onChange={(e) => setGoals({ ...goals, target_cpa: e.target.value })} />
              </div>
              <div className="field">
                <label htmlFor="g-budget">Monthly ad budget{currency ? ` (${currency})` : ""}</label>
                <input id="g-budget" className="input" type="number" min="0" step="1" placeholder="Not set" value={goals.monthly_budget} onChange={(e) => setGoals({ ...goals, monthly_budget: e.target.value })} />
              </div>
            </div>
            {!currency && (goals.target_cpa || goals.monthly_budget) && (
              <span className="hint">Money targets need a currency: set the reporting currency in Settings, or skip them for now.</span>
            )}
            {error && <span className="error-text">{error}</span>}
            <div className="spread">
              <button type="button" className="btn btn-ghost" disabled={busy} onClick={() => finish(org).catch((err) => setError(handleError(err)))}>
                Skip for now
              </button>
              <button className="btn btn-primary btn-lg" disabled={busy}>
                {busy ? "Saving…" : "Continue"} <IconArrowRight />
              </button>
            </div>
          </form>
        </>
      )}
    </OnboardingLayout>
  );
}

export default function Page() {
  return (
    <Suspense fallback={<FullPageLoading />}>
      <Onboarding />
    </Suspense>
  );
}
