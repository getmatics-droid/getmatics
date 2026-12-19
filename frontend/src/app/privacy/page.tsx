import type { Metadata } from "next";
import { LegalPage, Operator } from "@/components/Legal";
import { contactEmail } from "@/lib/legal";

export const metadata: Metadata = { title: "Privacy Policy · getmatics" };

export default function Privacy() {
  const email = contactEmail();
  return (
    <LegalPage title="Privacy Policy">
      <p>
        This policy explains what getmatics collects, why, who it is shared with, how long it is kept, and the
        choices you have. getmatics is a product of <Operator />, the company that operates it (&quot;we&quot;). Questions:{" "}
        <a href={`mailto:${email}`}>{email}</a>.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          <b>Account details</b>: your name and email address, from our sign-in provider when you create an account.
        </li>
        <li>
          <b>Workspace details you enter</b>: business name, website, industry, country, currency, time zone,
          business goals and targets, and the people you invite.
        </li>
        <li>
          <b>Google Ads data</b>: when you connect Google Ads we receive a Google refresh token (stored encrypted)
          and import, read-only, the accounts you select: account names, campaigns, ad groups, ads, keywords,
          search terms, products, conversion action settings and daily performance figures (impressions, clicks,
          cost, conversions and conversion value, with device, country and hour breakdowns). The Google login&apos;s
          email address is shown so you know which login is connected.
        </li>
        <li>
          <b>Shopify store data</b>: when you connect a Shopify store we receive access tokens (stored encrypted) and
          import, read-only, orders, order lines, refunds, discounts, sales channels, products, variants and cost per
          item. A customer is kept only as Shopify&apos;s numeric customer id, to count new and returning customers;
          we do not request or store customer names, emails, phone numbers or addresses.
        </li>
        <li>
          <b>AI connections</b>: when you connect getmatics to an AI assistant such as ChatGPT or Claude, we record which app
          you approved, for which workspace, and when it was last used. We store access tokens only as one-way
          hashes.
        </li>
        <li>
          <b>Security records</b>: an audit log of connections, disconnections, AI access granted or revoked, and
          exports, and server logs (request path, time, IP address) used to keep the service running and secure.
        </li>
      </ul>
      <p>
        We do not collect payment card data, government identifiers, health data or passwords (sign-in is handled by
        our sign-in provider). We do not use tracking cookies or advertising trackers. The only cookies are the ones
        that keep you signed in and protect sign-in flows.
      </p>

      <h2>How we use it</h2>
      <ul>
        <li>To show your reports, sales, insights and goal progress in getmatics.</li>
        <li>
          To answer questions you ask an AI assistant you connected: the assistant receives only the figures needed
          for that question, from the one workspace you chose when connecting.
        </li>
        <li>To keep the service secure, fix problems and contact you about your account.</li>
      </ul>
      <p>
        We do not sell your data, use it for advertising, or use it to train AI models. We never change your Google
        Ads campaigns: access is read-only.
      </p>

      <h2>Google user data</h2>
      <p>
        getmatics&apos; use and transfer of information received from Google APIs adheres to the{" "}
        <a href="https://developers.google.com/terms/api-services-user-data-policy">
          Google API Services User Data Policy
        </a>
        , including the Limited Use requirements. Google Ads data is used only to provide the reporting and
        question-answering features you see in getmatics, is not transferred to others except as needed to provide
        those features (including to an AI assistant you connected yourself), for security, or to comply with law,
        and is never used for advertising or to train AI models. People at getmatics do not read your Google data
        unless you ask us to for support, it is needed for security, or the law requires it.
      </p>

      <h2>Who we share it with</h2>
      <ul>
        <li>Service providers that run getmatics for us: server hosting, where our database also runs (Hostinger), and sign-in (WorkOS).</li>
        <li>
          AI assistants you connect yourself, such as ChatGPT (OpenAI) or Claude (Anthropic). Their use of the answers is covered by their
          own privacy policies.
        </li>
        <li>People you invite to your organization or workspaces, according to the role you give them.</li>
        <li>Authorities, when the law requires it.</li>
      </ul>

      <h2>How long we keep it</h2>
      <ul>
        <li>Imported Google Ads data: while the account is connected, for the history period you chose (up to 4 years).</li>
        <li>
          Disconnecting Google deletes the stored Google token at once. Owners and admins can delete an account&apos;s
          imported data at any time in Integrations; it is deleted at once.
        </li>
        <li>
          Uninstalling the getmatics app from a Shopify store deletes its stored tokens at once; Shopify then asks us
          to erase the store&apos;s data, which we do automatically. When Shopify asks us to redact a customer, we
          remove that customer&apos;s id from the orders.
        </li>
        <li>AI connection tokens expire within 60 days of last use, and end at once when you disconnect them.</li>
        <li>Server logs: 30 days. Audit log: while your organization exists.</li>
        <li>When you ask us to delete your account, we delete your data within 30 days.</li>
      </ul>

      <h2>Your choices</h2>
      <ul>
        <li>Disconnect Google Ads, or remove an AI connection, at any time in getmatics.</li>
        <li>
          You can also remove getmatics&apos; access in your Google Account at{" "}
          <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.
        </li>
        <li>
          Ask for a copy of your data, a correction, or deletion of your account by writing to{" "}
          <a href={`mailto:${email}`}>{email}</a>. We answer within 30 days.
        </li>
      </ul>

      <h2>Security</h2>
      <p>
        Data is encrypted in transit (HTTPS) and at rest. Google tokens are additionally encrypted with our own key.
        Each organization&apos;s data is separated in the database, and every request is checked against your role.
      </p>

      <h2>Children</h2>
      <p>getmatics is a business tool and is not intended for children under 13.</p>

      <h2>Changes</h2>
      <p>
        When this policy changes we update the date above, and for important changes we tell account owners by email
        before the change applies.
      </p>
    </LegalPage>
  );
}
