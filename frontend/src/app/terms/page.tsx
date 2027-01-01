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
        AI assistants such as ChatGPT and Claude. getmatics is operated by <Operator /> (&quot;we&quot;). By creating an
        account or connecting getmatics you agree to them.
      </p>

      <h2>The service</h2>
      <p>
        getmatics imports data from the advertising, online store and website analytics accounts you connect, shows
        reports and insights, and answers questions about that data, in the web app and through AI assistants you
        connect. Access is read-only: getmatics never changes your campaigns, budgets, bids or store.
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

      <h2>Plans and prices</h2>
      <p>
        getmatics has a Free plan and a paid Pro plan. Pro is bought for one workspace (one business or one client)
        at a time. What each plan includes and what it costs is on the{" "}
        <a href="https://getmatics.com/pricing/">pricing page</a> and in <b>Settings &gt; Billing &amp; Plan</b>. Prices are
        in US dollars and without tax. Sales tax, VAT or similar taxes are added at checkout where they apply.
      </p>
      <p>
        You are never charged unless you buy a paid plan yourself. If you started using getmatics before it had paid
        plans, we tell you in advance when the limits of the Free plan will apply to you.
      </p>

      <h2>Payment and renewal</h2>
      <ul>
        <li>
          <b>Pro renews automatically</b> every month (every 30 days through Shopify) or every year, whichever you chose, and your payment method is
          charged the price of the plan each time, until you cancel.
        </li>
        <li>
          If the workspace had a Shopify store connected before you bought Pro, you approve the plan in Shopify and it is
          charged on that store&apos;s Shopify bill, under Shopify&apos;s terms. Connecting a store is free and never
          starts a charge by itself. Removing the getmatics app from the store ends the plan&apos;s renewal.
        </li>
        <li>
          All other payments are handled by Stripe on its own pages. Stripe may act as the seller of your plan. Your checkout,
          receipts and card statement then say &quot;Sold through Link&quot; (Link is Stripe&apos;s service), and{" "}
          <a href="https://link.com/terms">Link&apos;s terms</a> apply to the payment as well as these terms. We provide
          getmatics to you in either case.
        </li>
        <li>
          If a payment fails, it is tried again over the following days. If it still fails, the workspace loses Pro.
          Your data is kept.
        </li>
        <li>
          Changing from monthly to yearly takes effect right away, and what is left of the month you paid
          for is taken off the price or credited on your Shopify bill. Changing from
          yearly to monthly takes effect when the paid year ends.
        </li>
        <li>
          If we raise the price of a plan you already pay for, we email you at least 30 days before a renewal at the
          new price, so you can cancel first.
        </li>
      </ul>

      <h2 id="refunds">Cancelling and refunds</h2>
      <ul>
        <li>
          <b>You can cancel at any time</b> in <b>Settings &gt; Billing &amp; Plan</b>. Pro keeps working
          until the end of the
          time you paid for, and you are not charged again.
        </li>
        <li>
          <b>Yearly plans: full refund within 14 days.</b> Write to <a href={`mailto:${email}`}>{email}</a> within 14
          days of a yearly payment and we refund all of it. Pro ends when the payment is refunded.
        </li>
        <li>
          Other payments, including monthly ones, are not refunded for time you did not use, unless the law gives you
          that right.
        </li>
        <li>When Stripe is the seller, you can also ask Link&apos;s support for a refund, and Stripe may decide to give one.</li>
        <li>
          After Pro ends, the workspace is on the Free plan, or is locked if your account already has a free workspace. A
          locked workspace&apos;s data is kept until you ask us to delete it.
        </li>
      </ul>

      <h2>Question credits and referrals</h2>
      <p>
        On the Free plan, questions to getmatics AI insights use credits: you get a number of them each week, and unused ones do not
        carry over. You earn extra credits when someone new signs up with your referral link and buys a paid plan.
        Credits only work in getmatics, have no cash value and cannot be transferred or sold. We may take back credits
        earned by abuse, such as referring yourself. We may change or end the referral offer. Credits you already earned stay yours.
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
        claim (zero if you only used the Free plan). Nothing in these terms limits liability that cannot be limited by law.
      </p>

      <h2>Ending</h2>
      <p>
        You can stop using getmatics and ask us to delete your account at any time. Cancel any paid plan first, so it
        does not renew. We may suspend accounts that break these terms, after telling you why where we can. If we stop
        offering getmatics while you have a paid plan, we refund the time you paid for and could not use.
      </p>

      <h2>Law and contact</h2>
      <p>
        These terms are governed by the laws of {LEGAL.jurisdiction || "[jurisdiction]"}. Questions:{" "}
        <a href={`mailto:${email}`}>{email}</a>.
      </p>
    </LegalPage>
  );
}
