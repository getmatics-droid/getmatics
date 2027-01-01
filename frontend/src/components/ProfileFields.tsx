"use client";

/*
 * Business profile fields, shared by onboarding and Settings. Every field is
 * optional: an empty field stays unknown, never a guessed default.
 */

import { BUSINESS_MODELS, BusinessModel, Profile } from "@/lib/api";

const COUNTRIES = [
  "US", "CA", "GB", "IE", "AU", "NZ", "DE", "FR", "ES", "IT", "NL", "BE", "SE", "NO", "DK", "FI",
  "PL", "PT", "AT", "CH", "AE", "SA", "QA", "PK", "IN", "BD", "SG", "MY", "PH", "ID", "JP", "KR",
  "CN", "HK", "BR", "MX", "AR", "CL", "CO", "ZA", "NG", "EG", "KE", "TR",
];
const CURRENCIES = [
  "USD", "EUR", "GBP", "CAD", "AUD", "NZD", "CHF", "SEK", "NOK", "DKK", "PLN", "AED", "SAR", "QAR",
  "PKR", "INR", "BDT", "SGD", "MYR", "PHP", "IDR", "JPY", "KRW", "CNY", "HKD", "BRL", "MXN", "ZAR",
  "NGN", "EGP", "KES", "TRY",
];

function countryName(code: string): string {
  try {
    return new Intl.DisplayNames(["en"], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

function timeZones(): string[] {
  try {
    return (Intl as unknown as { supportedValuesOf: (k: string) => string[] }).supportedValuesOf("timeZone");
  } catch {
    return ["UTC"];
  }
}

export function browserTimeZone(): string | null {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || null;
  } catch {
    return null;
  }
}

export type ProfileForm = { [K in keyof Profile]: string };

export function toForm(p: Partial<Profile>): ProfileForm {
  return {
    website: p.website ?? "",
    industry: p.industry ?? "",
    business_model: p.business_model ?? "",
    country: p.country ?? "",
    currency: p.currency ?? "",
    time_zone: p.time_zone ?? "",
  };
}

export function fromForm(f: ProfileForm): Profile {
  const v = (s: string) => (s.trim() === "" ? null : s.trim());
  return {
    website: v(f.website),
    industry: v(f.industry),
    business_model: (v(f.business_model) as BusinessModel | null) ?? null,
    country: v(f.country),
    currency: v(f.currency),
    time_zone: v(f.time_zone),
  };
}

export function ProfileFields({
  value,
  onChange,
  disabled = false,
  idPrefix = "p",
}: {
  value: ProfileForm;
  onChange: (v: ProfileForm) => void;
  disabled?: boolean;
  idPrefix?: string;
}) {
  const set = (k: keyof ProfileForm) => (e: { target: { value: string } }) => onChange({ ...value, [k]: e.target.value });
  const id = (k: string) => `${idPrefix}-${k}`;
  const all = timeZones();
  const zones = value.time_zone && !all.includes(value.time_zone) ? [value.time_zone, ...all] : all;
  return (
    <div className="profile-grid">
      <div className="field">
        <label htmlFor={id("model")}>Business model</label>
        <select id={id("model")} className="input" value={value.business_model} onChange={set("business_model")} disabled={disabled}>
          <option value="">Not set</option>
          {Object.entries(BUSINESS_MODELS).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
        <span className="hint">Decides which metrics come first, e.g. sales or leads.</span>
      </div>
      <div className="field">
        <label htmlFor={id("industry")}>Industry</label>
        <input id={id("industry")} className="input" value={value.industry} onChange={set("industry")} disabled={disabled} placeholder="e.g. Outdoor gear" maxLength={120} />
      </div>
      <div className="field">
        <label htmlFor={id("website")}>Website</label>
        <input id={id("website")} className="input" value={value.website} onChange={set("website")} disabled={disabled} placeholder="https://" maxLength={300} inputMode="url" />
      </div>
      <div className="field">
        <label htmlFor={id("country")}>Main country</label>
        <select id={id("country")} className="input" value={value.country} onChange={set("country")} disabled={disabled}>
          <option value="">Not set</option>
          {COUNTRIES.map((c) => (
            <option key={c} value={c}>
              {countryName(c)}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={id("currency")}>Reporting currency</label>
        <select id={id("currency")} className="input" value={value.currency} onChange={set("currency")} disabled={disabled}>
          <option value="">Not set</option>
          {[...new Set([...(value.currency ? [value.currency] : []), ...CURRENCIES])].map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>
      <div className="field">
        <label htmlFor={id("tz")}>Reporting time zone</label>
        <select id={id("tz")} className="input" value={value.time_zone} onChange={set("time_zone")} disabled={disabled}>
          <option value="">Not set</option>
          {zones.map((z) => (
            <option key={z} value={z}>
              {z.replace(/_/g, " ")}
            </option>
          ))}
        </select>
      </div>
    </div>
  );
}
