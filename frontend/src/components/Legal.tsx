import { Brand } from "@/components/AppShell";
import { LEGAL, LEGAL_MISSING, operatorName } from "@/lib/legal";

/** Layout for the public Docs, Privacy, Terms and Support pages. */
export function LegalPage({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="legal">
      <header className="legal-head">
        <Brand />
        <nav className="row small" style={{ gap: 16 }}>
          <a href="/docs/">Docs</a>
          <a href="/privacy/">Privacy</a>
          <a href="/terms/">Terms</a>
          <a href="/support/">Support</a>
        </nav>
      </header>
      <main className="legal-body">
        <h1>{title}</h1>
        {LEGAL.effective && <p className="muted small">Effective {LEGAL.effective}</p>}
        {LEGAL_MISSING.length > 0 && (
          <p className="legal-draft small">
            Draft: {LEGAL_MISSING.join(", ")} still to be filled in (frontend/src/lib/legal.ts).
          </p>
        )}
        {children}
      </main>
    </div>
  );
}

export function LegalFooter() {
  return (
    <footer className="legal-foot small muted">
      <a href="/docs/">Docs</a>
      <a href="/privacy/">Privacy</a>
      <a href="/terms/">Terms</a>
      <a href="/support/">Support</a>
    </footer>
  );
}

/** The company that operates getmatics, linked to its website, with the registered
 * company behind its trade name. */
export function Operator() {
  const name = LEGAL.operatorUrl ? <a href={LEGAL.operatorUrl}>{operatorName()}</a> : <>{operatorName()}</>;
  return LEGAL.legalEntity ? (
    <>
      {name}, a trade name of {LEGAL.legalEntity}
    </>
  ) : (
    name
  );
}
