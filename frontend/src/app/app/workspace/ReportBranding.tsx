"use client";

/* Settings > Organization > Report branding: what an agency's clients see on their reports. */

import { FormEvent, useEffect, useRef, useState } from "react";
import { api, ReportBranding } from "@/lib/api";
import { DEFAULT_BRAND_COLOR, logoDataUrl } from "@/lib/report";
import { handleError } from "@/lib/session";

export function ReportBrandingCard({ orgId }: { orgId: string }) {
  const [b, setB] = useState<ReportBranding | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const file = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api
      .reportBranding(orgId)
      .then(setB)
      .catch((err) => setMsg({ ok: false, text: handleError(err) ?? "Could not load report branding." }));
  }, [orgId]);

  const status = msg && (
    <span className="small" role="status" style={msg.ok ? undefined : { color: "var(--down)" }}>
      {msg.text}
    </span>
  );
  if (!b) return status || <p className="small muted">Loading…</p>;

  const change = (patch: Partial<ReportBranding>) => {
    setB({ ...b, ...patch });
    setMsg(null);
  };
  const pick = async (f: File | undefined) => {
    if (!f) return;
    try {
      change({ logo: await logoDataUrl(f) });
    } catch (err) {
      setMsg({ ok: false, text: err instanceof Error ? err.message : "This picture could not be used." });
    }
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      setB(await api.saveReportBranding(orgId, { name: b.name, logo: b.logo, color: b.color, contact: b.contact }));
      setMsg({ ok: true, text: "Saved. New and past reports use it." });
    } catch (err) {
      setMsg({ ok: false, text: handleError(err) ?? "Could not save." });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="stack" style={{ gap: 16 }} onSubmit={save}>
      <div className="field">
        <span className="label">Logo</span>
        <div className="row wrap" style={{ gap: 12 }}>
          {/* Always on white: that is how it prints. */}
          <span className="rb-logo">{b.logo ? <img src={b.logo} alt="Your logo" /> : <span className="small">No logo yet</span>}</span>
          <input
            ref={file}
            type="file"
            accept="image/png,image/jpeg,image/webp,image/svg+xml"
            className="sr-only"
            tabIndex={-1}
            aria-label="Logo file"
            onChange={(e) => {
              void pick(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => file.current?.click()}>
            {b.logo ? "Replace" : "Choose a file"}
          </button>
          {b.logo && (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => change({ logo: null })}>
              Remove
            </button>
          )}
        </div>
        <span className="hint">PNG, JPG, SVG or WebP. Reports are printed on white, so use the version of your logo for light backgrounds.</span>
      </div>
      <div className="profile-grid">
        <div className="field">
          <label htmlFor="rb-name">Name on reports</label>
          <input id="rb-name" className="input" maxLength={120} value={b.name ?? ""} placeholder={b.default_name ?? ""} onChange={(e) => change({ name: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor="rb-contact">Contact line</label>
          <input id="rb-contact" className="input" maxLength={200} value={b.contact ?? ""} placeholder="hello@youragency.com · youragency.com" onChange={(e) => change({ contact: e.target.value })} />
        </div>
        <div className="field">
          <label htmlFor="rb-color">Brand color</label>
          <div className="row" style={{ gap: 10 }}>
            <input id="rb-color" type="color" className="rb-color" value={b.color ?? DEFAULT_BRAND_COLOR} onChange={(e) => change({ color: e.target.value })} />
            <span className="small tabular">{b.color ?? "Default"}</span>
            {b.color && (
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => change({ color: null })}>
                Use default
              </button>
            )}
          </div>
        </div>
      </div>
      <div className="row wrap" style={{ gap: 10 }}>
        <button className="btn btn-primary btn-sm" disabled={busy}>
          {busy ? "Saving…" : "Save branding"}
        </button>
        {status}
      </div>
    </form>
  );
}
