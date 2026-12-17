import type { Metadata } from "next";
import { LegalPage, Operator } from "@/components/Legal";
import { contactEmail, LEGAL } from "@/lib/legal";

export const metadata: Metadata = { title: "Terms of Service · getmatics" };

export default function Terms() {
  const email = contactEmail();
  return (
    <LegalPage title="Terms of Service">
      <p>
        These terms apply to your use of getmatics, including the getmatics web app and the getmatics plugin for
        AI assistants such as ChatGPT and Claude. getmatics is a product of <Operator />, the company that operates it (&quot;we&quot;). By creating an
        account or connecting getmatics you agree to them.
      </p>

      <h2>The service</h2>
      <p>
        getmatics imports data from advertising accounts you connect (Google Ads today), shows reports and
        insights, and answers questions about that data, in the web app and through AI assistants you connect.
        Access to Google Ads is read-only: getmatics never changes your campaigns, budgets or bids.
      </p>

      <h2>Your account</h2>
      <ul>
        <li>You must be able to form a binding contract and be at least 18, or use getmatics for a business.</li>
        <li>Keep your sign-in secure. You are responsible for what happens in your account and for the people you invite.</li>
        <li>Only connect advertising accounts you are allowed to access, and only share data with people allowed to see it.</li>
      </ul>

      <h2>Your data</h2>
      <p>
        You keep all rights to your data. You let us process it only to provide getmatics to you, as described in
        the <a href="/privacy/">Privacy Policy</a>. You can disconnect sources and delete imported data at any time.
      </p>

      <h2>Figures and insights</h2>
      <p>
        Figures come from the platforms you connect and are shown as those platforms report them. Conversions and
        conversion value are platform-reported, not verified sales or revenue. Insights and AI answers are
        information to help you decide, not professional advice; check important decisions against the source
        platform. Recent days can change while platforms record late conversions.
      </p>

      <h2>Acceptable use</h2>
      <p>
        Do not misuse getmatics: no attempts to reach other customers&apos; data, to overload or break the service,
        to get around limits or security, or to use it against the law or the terms of the platforms you connect.
      </p>

      <h2>Price</h2>
      <p>
        getmatics is currently free. If we introduce paid plans we will tell you in advance, and nothing you use
        today will start costing money without your agreement.
      </p>

      <h2>Availability and changes</h2>
      <p>
        We work to keep getmatics available and accurate but provide it &quot;as is&quot;, without guarantees of
        uninterrupted service. We may change or stop features; for important changes we tell account owners in
        advance.
      </p>

      <h2>Liability</h2>
      <p>
        To the extent the law allows, we are not liable for indirect or consequential losses, or for decisions made
        using getmatics, and our total liability is limited to the amount you paid us in the 12 months before the
        claim (zero while getmatics is free). Nothing in these terms limits liability that cannot be limited by law.
      </p>

      <h2>Ending</h2>
      <p>
        You can stop using getmatics and ask us to delete your account at any time. We may suspend accounts that
        break these terms, after telling you why where we can.
      </p>

      <h2>Law and contact</h2>
      <p>
        These terms are governed by the laws of {LEGAL.jurisdiction || "[jurisdiction]"}. Questions:{" "}
        <a href={`mailto:${email}`}>{email}</a>.
      </p>
    </LegalPage>
  );
}
