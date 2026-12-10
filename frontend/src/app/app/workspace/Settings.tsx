"use client";

/*
 * Settings: the workspace's business goals (what insights judge against) and its details.
 * A target that is not set shows "Not set", never zero.
 */

import { ReactNode, useEffect, useState } from "react";
import Link from "next/link";
import { api, Me, Targets, Workspace } from "@/lib/api";
import { handleError } from "@/lib/session";
import { money } from "@/lib/format";
import { workspaceHref } from "@/components/AppShell";
import { Note } from "@/components/ui";
import { TargetsCard } from "./Targets";

const ROLE: Record<string, string> = { owner: "Owner", admin: "Admin", analyst: "Analyst (read only)" };

function Tile({ label, value }: { label: string; value: string | null }) {
  return (
    <div className="card goal-tile">
      <span className="label">{label}</span>
      <span className={`value ${value === null ? "unset" : ""}`}>{value ?? "Not set"}</span>
    </div>
  );
}

function Section({ title, extra, children }: { title: string; extra?: ReactNode; children: ReactNode }) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
        {extra}
      </div>
      <div className="card-body">{children}</div>
    </section>
  );
}

export function SettingsView({
  me,
  workspace,
  accounts,
  head,
}: {
  me: Me;
  workspace: Workspace;
  accounts: { customer_id: string; name: string | null; currency_code: string | null }[];
  head: ReactNode;
}) {
  const [t, setT] = useState<Targets | null>(null);
  const [error, setError] = useState<string | null>(null);
  const currencies = [...new Set(accounts.map((a) => a.currency_code).filter(Boolean))] as string[];
  const defaultCurrency = currencies.length === 1 ? currencies[0] : null;

  useEffect(() => {
    api
      .targets(workspace.id)
      .then(setT)
      .catch((err) => setError(handleError(err, "Could not load business goals.") ?? "Could not load business goals."));
  }, [workspace.id]);

  const org = me.organizations.find((o) => o.id === workspace.organization_id);
  const cur = t?.currency ?? defaultCurrency;
  const n = (v: number | string | null | undefined) => (v === null || v === undefined || v === "" ? null : Number(v));
  const roas = n(t?.target_roas);
  const cpa = n(t?.target_cpa);
  const budget = n(t?.monthly_budget);

  return (
    <div className="stack" style={{ gap: 16 }}>
      {head}
      <div>
        <h2 style={{ marginBottom: 4 }}>Business goals</h2>
        <p className="small muted">
          Insights judge campaigns against these goals. Without them, campaigns are compared with the account&apos;s own average. See them at work on{" "}
          <Link href={workspaceHref(workspace.id, "insights")}>Insights</Link>.
        </p>
      </div>
      {error && <Note tone="bad" title="Business goals">{error}</Note>}
      {t && (
        <div className="goal-tiles">
          <Tile label="Target ROAS" value={roas === null ? null : `${roas.toFixed(roas % 1 ? 2 : 1)}×`} />
          <Tile label="Target cost per conversion" value={cpa === null ? null : money(cpa, cur)} />
          <Tile label="Monthly ad budget" value={budget === null ? null : money(budget, cur)} />
        </div>
      )}
      <Section title="Objective and targets" extra={<span className="xsmall muted">Editable per workspace</span>}>
        <TargetsCard workspaceId={workspace.id} currency={defaultCurrency} onSaved={setT} />
      </Section>
      <Section title="Workspace">
        <dl className="details">
          <dt>Workspace</dt>
          <dd>{workspace.name}</dd>
          <dt>Organization</dt>
          <dd>{org?.name ?? "—"}</dd>
          <dt>Your role</dt>
          <dd>{org ? ROLE[org.role] ?? org.role : "—"}</dd>
          <dt>Ad accounts</dt>
          <dd>
            {accounts.length
              ? accounts.map((a) => `${a.name ?? a.customer_id} (${a.currency_code ?? "currency unknown"})`).join(", ")
              : "None selected yet"}{" "}
            · <Link href={workspaceHref(workspace.id, "data")}>Manage in Integrations</Link>
          </dd>
          <dt>Workspace ID</dt>
          <dd className="mono xsmall">{workspace.id}</dd>
        </dl>
      </Section>
    </div>
  );
}
