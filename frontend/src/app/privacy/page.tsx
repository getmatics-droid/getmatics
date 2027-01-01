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
        choices you have. getmatics is operated by <Operator /> (&quot;we&quot;). Questions:{" "}
        <a href={`mailto:${email}`}>{email}</a>.
      </p>

      <h2>What we collect</h2>
      <ul>
        <li>
          <b>Account details</b>: your name and email address, from our sign-in provider when you create an account.
        </li>
        <li>
          <b>Workspace details you enter</b>: business name, website, industry, country, currency, time zone,
          business goals and targets, business costs (payment fees, shipping, fixed monthly costs, average margin), and
          the people you invite.
        </li>
        <li>
          <b>Google Ads data</b>: when you connect Google Ads we receive a Google refresh token (stored encrypted)
          and import, read-only, the accounts you select: account names, campaigns, ad groups, ads, keywords,
          search terms, products, conversion action settings and daily performance figures (impressions, clicks,
          cost, conversions and conversion value, with device, country and hour breakdowns). The Google login&apos;s
          email address is shown so you know which login is connected.
        </li>
        <li>
          <b>Google Analytics and Search Console data</b>: when you connect either one we receive a separate Google
          refresh token (stored encrypted) with read-only permission for that product. We import, for the properties
          and sites you add, daily totals: visits, engagement, new users, key events, purchases and revenue by channel,
          source and landing page (Google Analytics), and Google Search clicks, impressions and positions by search
          query and page (Search Console). These are totals: we do not receive data about individual visitors.
        </li>
        <li>
          <b>Meta Ads data</b>: when you connect Meta Ads (Facebook and Instagram ads) with Facebook Login, we
          receive an access token (stored encrypted) with read-only permission (ads_read, and business_management to
          list ad accounts shared with you through a business portfolio). We import, for the ad accounts you select:
          account and business portfolio names, campaigns, ad sets, ads, and daily performance figures (impressions,
          link clicks, spend, results by event such as purchases and leads, and their value, with device, country and
          Facebook/Instagram placement breakdowns). The Facebook login&apos;s name and id are shown so you know which login
          is connected. We do not receive your Facebook password, posts, friends or audiences.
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
          <b>Questions you ask in getmatics</b>: the text of a question you ask getmatics AI insights. We do not store
          it on our servers; it is sent to Google&apos;s Gemini API to be answered (see below). Your chats on the
          getmatics AI page are kept only in your browser, until you delete them or sign out there.
        </li>
        <li>
          <b>Payments and plans</b>: when you buy a paid plan, you enter your payment details, name and billing address on
          Stripe&apos;s pages. Card details go to Stripe and never reach our servers. We give Stripe your
          email address and the names of your organization and
          workspace. We store the plan&apos;s status, how often it is paid, its renewal or end date, and Stripe&apos;s
          numbers for the customer and subscription. In our Stripe account we can see your name, email, billing address,
          payments, and the type and last four digits of a card. If the plan is on a store&apos;s Shopify bill, you approve it
          in Shopify and Stripe gets nothing: we store the same plan details with Shopify&apos;s number for the
          subscription and the store&apos;s address, and see the store and its charges in our Shopify Partner account.
        </li>
        <li>
          <b>Credits and referrals</b>: how many questions you asked in a week, and, if you signed up with someone&apos;s
          referral link, whose link it was and whether you bought a plan. The person who shared the link
          sees only how many people signed up and how many
          bought a plan, not who.
        </li>
        <li>
          <b>Security records</b>: an audit log of connections, disconnections, AI access granted or revoked, and
          exports, and server logs (request path, time, IP address) used to keep the service running and secure.
        </li>
      </ul>
      <p>
        We do not collect full card numbers, government identifiers, health data or passwords (sign-in is handled by
        our sign-in provider). We do not use tracking cookies or advertising trackers. The only cookies are the ones
        that keep you signed in and protect sign-in flows, and, if you open someone&apos;s referral link, one that
        remembers the link until you sign up, for up to 30 days.
      </p>

      <h2>How we use it</h2>
      <ul>
        <li>To show your reports, sales, insights and goal progress in getmatics.</li>
        <li>
          To answer questions you ask an AI assistant you connected: the assistant receives only the figures needed
          for that question, from the one workspace you chose when connecting.
        </li>
        <li>
          To answer questions you ask inside getmatics with getmatics AI insights: see &quot;getmatics AI insights&quot;
          below.
        </li>
        <li>To provide the plan you chose, take payments, give refunds and credit referrals.</li>
        <li>To keep the service secure, fix problems and contact you about your account.</li>
      </ul>
      <p>
        We do not sell your data or use it for advertising, and we do not train AI models with it ourselves. We never
        change your Google Ads campaigns or your store: access is read-only.
      </p>

      <h2>getmatics AI insights</h2>
      <p>
        getmatics AI insights answers the business questions you ask inside getmatics. When you ask one, we send the question and a summary of the workspace&apos;s figures for
        the selected period to Google&apos;s Gemini API, which writes the answer. The summary can include totals and
        names of campaigns, keywords, search terms and products, with their Google Ads figures (spend, clicks,
        conversions, conversion value), your store&apos;s sales totals, product sales and estimated profit, goals
        and targets. It never includes the amounts of the separate business costs you enter. It also never
        includes customer names, emails, phone numbers, addresses or access tokens. On the getmatics AI page, a
        follow-up question is sent together with up to six earlier questions and AI answers of the same chat, so it
        can be understood.
      </p>
      <p>
        It never includes Meta Ads data either: no Meta ad account, campaign, ad set or ad names, no Meta figures, and
        no totals that contain them (store figures such as Total ROAS are then worked out with Google Ads spend only).
        Questions about Meta, Facebook or Instagram ads are not sent to Gemini, and answers say when Meta figures were
        left out.
      </p>
      <p>
        Google Analytics and Search Console data is never included either: no visits, channels, landing pages, search
        queries, clicks or positions. getmatics answers questions about them itself, without an AI model.
      </p>
      <p>
        getmatics uses Gemini as a paid service. Under Google&apos;s{" "}
        <a href="https://ai.google.dev/gemini-api/terms">Gemini API Additional Terms of Service</a>, Google processes
        what is sent as our data processor, does not use it to improve its products or train its models, and keeps
        it only for a limited time to detect abuse, keep the service secure and meet legal requirements. If you
        don&apos;t want any figures sent to Gemini, don&apos;t use getmatics AI insights: everything else in getmatics,
        and the ChatGPT and Claude connections, work without it. Questions that match getmatics&apos; built-in answers
        may be answered without Gemini.
      </p>

      <h2>Google user data</h2>
      <p>
        getmatics&apos; use and transfer of information received from Google APIs adheres to the{" "}
        <a href="https://developers.google.com/terms/api-services-user-data-policy">
          Google API Services User Data Policy
        </a>
        , including the Limited Use requirements. Google Ads, Google Analytics and Search Console data is used only to provide the reporting and
        question-answering features you see in getmatics, is not transferred to others except as needed to provide
        those features (including to an AI assistant you connected yourself and, for Google Ads data only, to
        Google&apos;s Gemini API when you ask a question in getmatics, as described above), for security, or to comply with law, and is never used
        for advertising. We do not use it to train AI models. People at getmatics do not read your Google data
        unless you ask us to for support, it is needed for security, or the law requires it.
      </p>

      <h2 id="meta">Meta user data and how to delete it</h2>
      <p>
        Data from Meta&apos;s Marketing API is used only to provide the reporting and question-answering features you see
        in getmatics, read-only. It is not sold, not used for advertising, not used to train AI models, and never sent to
        Google&apos;s Gemini API. Apart from our hosting provider, it is shared only with an AI assistant you connect
        yourself (such as ChatGPT or Claude), when you ask it a question. getmatics never creates or changes ads, budgets or audiences.
      </p>
      <p>To delete the Meta data getmatics holds about you:</p>
      <ol>
        <li>
          In getmatics, open <b>Integrations &gt; Meta Ads &gt; Manage</b> and choose <b>Disconnect</b> on your Facebook login.
          This deletes that workspace&apos;s stored token at once. Each workspace has its own Meta connection, so repeat this
          in every workspace where you connected; getmatics&apos; permission at Meta is removed with the last one.
        </li>
        <li>
          Owners and admins can delete each Meta ad account&apos;s imported data in <b>Integrations &gt; Meta Ads &gt; Manage &gt;
          Import details &gt; Delete imported data</b>; it is deleted at once.
        </li>
        <li>
          You can also remove getmatics in Facebook under <b>Settings &amp; privacy &gt; Settings &gt; Business integrations</b>
          (or Apps and websites). That stops our access; to have the imported data deleted as well, use step 2 or write to
          us.
        </li>
        <li>
          Or email <a href={`mailto:${email}?subject=Delete%20my%20Meta%20data`}>{email}</a> with the subject &quot;Delete my Meta
          data&quot;. We delete it within 30 days and confirm by email.
        </li>
      </ol>

      <h2>Who we share it with</h2>
      <ul>
        <li>Service providers that run getmatics for us: server hosting, where our database also runs (Hostinger), and sign-in (WorkOS, which stores your password and sends the sign-in emails).</li>
        <li>
          Google (Gemini API), as our data processor for questions you ask getmatics AI insights, as described in
          &quot;getmatics AI insights&quot;. Meta Ads, Google Analytics and Search Console data is never sent to Gemini.
        </li>
        <li>
          Stripe, which takes payments for paid plans and, when it acts as the seller (&quot;Sold through
          Link&quot;), also
          handles tax, receipts, refunds and payment support. Stripe uses payment data under its own{" "}
          <a href="https://stripe.com/privacy">privacy policy</a>. It never receives your advertising, store
          or website data.
        </li>
        <li>
          Shopify, which charges paid plans of workspaces with a Shopify store on the store&apos;s Shopify bill, under its
          own <a href="https://www.shopify.com/legal/privacy">privacy policy</a>. We give it the plan and its price.
        </li>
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
          Imported Google Analytics and Search Console data: until you remove the property or site in Integrations, which
          deletes its data at once, for the history period you chose (up to 48 and 16 months).
        </li>
        <li>
          Imported Meta Ads data: while the account is connected, for the history period you chose (up to 37 months).
          Disconnecting a Facebook login deletes its stored token at once (see &quot;Meta user data and how to delete it&quot;).
        </li>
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
        <li>
          Plan details: while the workspace exists. Payment records and invoices in Stripe and Shopify are kept for as long as tax and
          accounting law requires, also after you delete your account.
        </li>
        <li>When you ask us to delete your account, we delete your data within 30 days, except those payment records.</li>
      </ul>

      <h2>Your choices</h2>
      <ul>
        <li>Disconnect Google Ads, Google Analytics, Search Console or Meta Ads, or remove an AI connection, at any time in getmatics.</li>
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
        Data is encrypted in transit (HTTPS) and at rest. Google and Meta tokens are additionally encrypted with our own key.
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
