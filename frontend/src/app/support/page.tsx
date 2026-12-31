import type { Metadata } from "next";
import { LegalPage } from "@/components/Legal";
import { CLAUDE_LISTING_URL } from "@/lib/assistants";
import { contactEmail } from "@/lib/legal";

export const metadata: Metadata = { title: "Support · getmatics" };

export default function Support() {
  const email = contactEmail();
  return (
    <LegalPage title="Support">
      <p>
        Write to <a href={`mailto:${email}`}>{email}</a> and we will reply within two business days. Include the
        workspace name and what you asked or clicked; never send passwords or tokens.
      </p>

      <h2>Use getmatics in ChatGPT</h2>
      <ol>
        <li>
          <a href="/">Create a getmatics account</a>, connect your Shopify store, Google Ads or both, and choose
          what to import. The first import takes a few minutes.
        </li>
        <li>In ChatGPT, open the plugin directory, find getmatics and connect it.</li>
        <li>Sign in to getmatics when asked and choose the workspace ChatGPT may read.</li>
        <li>
          Ask, for example: &quot;What are my best-selling products in the last 30 days?&quot; or &quot;How did my Google
          Ads do in the last 30 days?&quot;
        </li>
      </ol>

      <h2>Use getmatics in Claude</h2>
      <ol>
        <li>
          <a href="/">Create a getmatics account</a> and connect your Shopify store, Google Ads or both.
        </li>
        <li>
          Open <a href={CLAUDE_LISTING_URL}>getmatics in Claude&apos;s directory</a> and connect it. You can also open{" "}
          <b>Customize &gt; Connectors</b> in Claude, choose <b>Add custom connector</b> and paste{" "}
          <code>https://mcp.getmatics.com/mcp</code>. On Team and Enterprise plans an Owner adds it under
          Organization settings &gt; Connectors first.
        </li>
        <li>Sign in to getmatics when asked and choose the workspace Claude may read.</li>
        <li>Ask, for example: &quot;Which campaigns spent the most last week and what did they return?&quot;</li>
      </ol>
      <p>
        In Claude Code, run <code>claude mcp add --transport http getmatics https://mcp.getmatics.com/mcp</code>{" "}
        and sign in with <code>/mcp</code>.
      </p>

      <h2>Common questions</h2>
      <p>
        <b>Can getmatics change my campaigns or my store?</b> No. Access is read-only; it reports and suggests what to review.
      </p>
      <p>
        <b>Why do recent conversions change?</b> Google keeps recording conversions for days after a click.
        Answers mention this when recent days are included.
      </p>
      <p>
        <b>Why does it say conversions, not sales?</b> Google reports conversions, which may be purchases, leads or
        sign-ups depending on your conversion actions. Verified
        sales, orders and revenue come from your Shopify store, once you connect it in Integrations.
      </p>
      <p>
        <b>How do I disconnect?</b> In getmatics, open AI connections and remove ChatGPT or Claude, or disconnect
        it in that assistant&apos;s settings. To remove Google access, disconnect it in Integrations or at{" "}
        <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.
      </p>
      <p>
        <b>How do I delete my data?</b> Owners and admins can delete an account&apos;s imported data in
        Integrations. To delete your whole account, write to us. See the <a href="/privacy/">Privacy Policy</a>.
      </p>
    </LegalPage>
  );
}
