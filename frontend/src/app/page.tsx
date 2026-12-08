export default function Home() {
  return (
    <main>
      <div style={{ display: "flex", alignItems: "center", gap: 10, marginTop: 40 }}>
        <span className="brand-mark">g</span>
        <h1 style={{ margin: 0 }}>getmatics</h1>
      </div>
      <p className="muted" style={{ fontSize: 17, marginTop: 12 }}>
        Connect your Google Ads accounts, keep their data up to date, export reports, and ask
        ChatGPT how your campaigns are doing.
      </p>
      <div className="card">
        <h2>Sign in</h2>
        <p className="muted">New here? The same button creates your account.</p>
        <a className="button" href="/auth/login">
          Sign in or sign up
        </a>
      </div>
    </main>
  );
}
