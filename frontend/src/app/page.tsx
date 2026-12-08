export default function Home() {
  return (
    <main>
      <h1>getmatics</h1>
      <p className="muted">
        Connect your Google Ads accounts and ask ChatGPT how your campaigns are doing.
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
