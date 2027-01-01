import type { Metadata } from "next";
import { LegalPage } from "@/components/Legal";
import { CLAUDE_LISTING_URL } from "@/lib/assistants";
import { contactEmail } from "@/lib/legal";

export const metadata: Metadata = {
  title: "Documentation · getmatics",
  description:
    "How to connect getmatics to Claude and ChatGPT, what its read-only tools do, and how it handles access, data and security.",
};

const MCP_URL = "https://mcp.getmatics.com/mcp";

const TOOLS: [string, string, string][] = [
  [
    "get_account_overview",
    "Get account overview",
    "The Google Ads accounts in the workspace, with currency, time zone, today's date there, which dates have data and when data was last synced.",
  ],
  [
    "get_performance_summary",
    "Get performance summary",
    "Totals for a period (spend, clicks, impressions, conversions, conversion value, CTR, CPC, cost per conversion, ROAS), compared with the previous period.",
  ],
  [
    "get_performance_trend",
    "Get performance trend",
    "The same figures per day, week or month, for questions about change over time.",
  ],
  [
    "get_performance_report",
    "Get performance report",
    "Ranks campaigns, ad groups, ads, keywords, search terms, Performance Max asset groups or Shopping products by a metric, with filters.",
  ],
  [
    "get_performance_breakdown",
    "Get performance breakdown",
    "Splits a period by device, country, hour of day or day of week.",
  ],
  [
    "get_insights",
    "Get insights and recommendations",
    "Rule-based diagnosis: best performers, spend without conversions, alerts and prioritised recommendations, each with its evidence and confidence.",
  ],
  [
    "get_goal_progress",
    "Get goal progress",
    "The workspace's business goals and this month's progress against each: month to date, projection and whether it is on track.",
  ],
  [
    "find_campaigns_and_ads",
    "Find campaigns and ads",
    "Finds campaigns, ad groups, asset groups, keywords and ads by name or text.",
  ],
  [
    "get_store_sales",
    "Get store sales",
    "Shopify sales for a period: orders, net sales, average order value, new and returning customers, and with ad spend: total ROAS, ad spend per new customer and estimated profit.",
  ],
  [
    "get_top_products",
    "Get top products",
    "Best Shopify products by net sales, units or gross profit, with margin where Shopify has a cost per item.",
  ],
  [
    "get_website_traffic",
    "Get website traffic",
    "Google Analytics 4 traffic for a period: sessions, engagement, new users, key events and GA4 revenue, by channel, source / medium and landing page.",
  ],
  [
    "get_search_performance",
    "Get search performance",
    "Organic Google Search performance from Search Console: clicks, impressions, CTR, average position, top queries and top pages.",
  ],
  [
    "get_metric_definitions",
    "Get metric definitions",
    "How each metric is defined and calculated, for example ROAS or CTR.",
  ],
];

export default function Docs() {
  const email = contactEmail();
  return (
    <LegalPage title="Documentation">
      <p>
        getmatics is an e-commerce intelligence platform. It imports your Google Ads performance and, if you have one,
        your Shopify store&apos;s sales into one workspace, and lets you ask an AI assistant such as Claude or ChatGPT
        about them in plain language. More integrations will follow. The connector is <b>read-only</b>: it can never
        change your campaigns, your store or any other data.
      </p>
      <p>
        MCP server URL: <code>{MCP_URL}</code> (Streamable HTTP, OAuth 2.1 sign-in).
      </p>

      <h2>Before you connect</h2>
      <ol>
        <li>
          <a href="https://app.getmatics.com/">Create a getmatics account</a>.
        </li>
        <li>
          Connect Google Ads and choose the ad accounts to import. Connecting a Shopify store, Google Analytics 4 and
          Search Console is optional. The first
          import takes a few minutes; after that, data refreshes automatically through the day.
        </li>
        <li>
          To connect an AI assistant you need the Owner, Admin, Manager or Analyst role in the workspace. Viewers and
          client viewers cannot.
        </li>
      </ol>

      <h2>Connect in Claude</h2>
      <p>
        <b>Free, Pro and Max plans.</b> Open{" "}
        <a href={CLAUDE_LISTING_URL}>getmatics in Claude&apos;s directory</a>. You can also open{" "}
        <b>Customize &gt; Connectors</b>, choose <b>Add custom connector</b>, paste <code>{MCP_URL}</code> and press Add
        (leave the advanced settings empty). Then press <b>Connect</b>, sign in to getmatics, pick the workspace Claude
        may read and press <b>Allow</b>. The Free plan allows one custom connector.
      </p>
      <p>
        <b>Team and Enterprise plans.</b> An Owner adds getmatics once for the organization under{" "}
        <b>Organization settings &gt; Connectors</b> (from the directory, or Add &gt; Custom with the URL above). Each
        member then connects it under Customize &gt; Connectors and signs in with their own getmatics account, so each
        person only reaches the workspaces they already have access to in getmatics. No client ID or secret is needed.
      </p>
      <p>
        <b>Claude Code.</b> Run <code>claude mcp add --transport http getmatics {MCP_URL}</code>, then sign in with{" "}
        <code>/mcp</code>.
      </p>
      <p>
        In a chat, turn connectors on or off from the <b>+</b> menu. Because every tool is read-only, Claude can run
        them without asking for confirmation each time.
      </p>

      <h2>Connect in ChatGPT</h2>
      <p>
        Once the getmatics plugin is listed, find it in ChatGPT&apos;s plugin directory and connect it. Until then, on
        plans that allow it, open <b>Plugins</b>, press <b>+</b>, choose <b>Add custom MCP server</b>, paste{" "}
        <code>{MCP_URL}</code> and choose OAuth sign-in.
      </p>

      <h2>Example questions</h2>
      <ul>
        <li>How did my Google Ads do in the last 30 days compared with the 30 days before?</li>
        <li>Which search terms spent the most last month without converting?</li>
        <li>Which campaigns have the best ROAS this quarter, and which are below my target?</li>
        <li>Am I on track for this month&apos;s sales goal?</li>
        <li>What were my store&apos;s net sales last week, and what was the total ROAS on ad spend?</li>
        <li>Which products made the most gross profit in November?</li>
        <li>How does performance differ between mobile and desktop?</li>
      </ul>

      <h2>Tools</h2>
      <p>
        All 11 tools only read data from the workspace you approved. Each one is marked <code>readOnlyHint: true</code>{" "}
        and <code>destructiveHint: false</code>.
      </p>
      <table className="docs-table">
        <thead>
          <tr>
            <th>Tool</th>
            <th>What it does</th>
          </tr>
        </thead>
        <tbody>
          {TOOLS.map(([name, title, what]) => (
            <tr key={name}>
              <td>
                <b>{title}</b>
                <br />
                <code className="xsmall">{name}</code>
              </td>
              <td>{what}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p>
        Answers use each account&apos;s or store&apos;s own currency and time zone, never add different currencies
        together, and say which period they cover. Without dates they cover the last 30 complete days. Google Ads
        conversions are platform-reported figures, not verified sales; sales and revenue come from Shopify.
      </p>

      <h2>Access and permissions</h2>
      <ul>
        <li>
          <b>One workspace per connection.</b> When you connect, you choose one workspace. The assistant can read
          only that workspace. To use another, connect again and pick it.
        </li>
        <li>
          <b>Your role still applies.</b> If your role changes to one without AI access, you are removed from the
          workspace, or the workspace is archived, the connection stops working at once.
        </li>
        <li>
          <b>Revoke at any time.</b> In getmatics open <b>AI connections</b> and remove the connection, or disconnect
          getmatics in Claude or ChatGPT. Revoking takes effect on the next request.
        </li>
        <li>
          <b>Read-only scope.</b> The only scope is <code>analytics.read</code>. getmatics&apos; own access to Google
          Ads and Shopify is read-only too.
        </li>
      </ul>

      <h2>Authentication</h2>
      <ul>
        <li>OAuth 2.1 authorization code flow with PKCE (S256), on getmatics&apos; own consent page.</li>
        <li>
          Clients identify themselves with a Client ID Metadata Document or Dynamic Client Registration (RFC 7591),
          so no client ID or secret has to be set up. Claude&apos;s callback{" "}
          <code>https://claude.ai/api/mcp/auth_callback</code> and Claude Code&apos;s local callback are supported.
        </li>
        <li>
          Discovery: protected resource metadata at{" "}
          <code>https://mcp.getmatics.com/.well-known/oauth-protected-resource</code>; authorization server{" "}
          <code>https://app.getmatics.com</code> (RFC 8414 metadata).
        </li>
        <li>
          Access tokens last one hour. Refresh tokens rotate on every use and expire after 60 days without use.
          Tokens are stored only as one-way hashes.
        </li>
        <li>
          Sign-in to getmatics uses WorkOS, which checks and stores passwords. getmatics passes your password on over an
          encrypted connection and never stores or logs it.
        </li>
      </ul>

      <h2>Data handling and security</h2>
      <ul>
        <li>
          The assistant receives only the figures a question needs, from the workspace you chose. getmatics does not
          receive or store your conversations.
        </li>
        <li>
          Shopify data excludes customer names, emails, phone numbers and addresses. Google and Shopify tokens are
          encrypted at rest.
        </li>
        <li>
          Every workspace is isolated in the database with row-level security, and connections and revocations are
          recorded in an audit log.
        </li>
        <li>
          Data is never sold or used for advertising, and we don&apos;t train AI models with it. Questions asked in getmatics AI
          insights are answered with Google&apos;s Gemini API as a paid service, which doesn&apos;t use them to improve
          Google&apos;s products. Meta Ads, Google Analytics and Search Console data is never sent to Gemini. Retention
          and deletion are described in the <a href="/privacy/">Privacy Policy</a>.
        </li>
        <li>All traffic uses HTTPS.</li>
      </ul>

      <h2>Limits</h2>
      <ul>
        <li>Data is as fresh as the last sync; ask &quot;when was data last synced?&quot; to check.</li>
        <li>History covers the period chosen per ad account (6 months by default, up to 4 years).</li>
        <li>Recent days&apos; Google Ads conversions can still change; answers say so.</li>
        <li>Requests are rate-limited (about 120 tool calls a minute per connection).</li>
        <li>Supported sources today: Google Ads and Shopify.</li>
      </ul>

      <h2>Support</h2>
      <p>
        Write to <a href={`mailto:${email}`}>{email}</a>. We reply within two business days. See also{" "}
        <a href="/support/">Support</a>, the <a href="/privacy/">Privacy Policy</a> and the{" "}
        <a href="/terms/">Terms</a>.
      </p>
    </LegalPage>
  );
}
