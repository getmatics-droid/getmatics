// Integration pages. What each one imports was checked against backend/src/getmatics/integrations and the privacy policy.
export type Integration = {
  slug: string; name: string; logo: string; kind: "Ads" | "Store" | "Website" | "Assistant"; title: string; lead: string; blurb: string; description: string;
  brings: [string, string][]; facts: [string, string][]; asks: string[]; hero: string; row: { mock: string; title: string; text: string }; steps: [string, string][]; faq: { q: string; a: string }[]; related: string[];
};
const pick = (p: string): [string, string][] => [["Open Integrations", `Create a workspace and choose ${p}.`], ["Sign in and allow reading", "You approve read-only access on the platform’s own page. getmatics never sees your password."], ["Choose accounts and history", "Pick what belongs to this workspace and how far back to import. Recent days arrive first."]];
const open = { q: "Is it open to everyone?", a: "It opens to new accounts in stages while the platform finishes its access review. If you can’t connect yet, write to support." };

export const integrations: Integration[] = [
  {
    slug: "google-ads", name: "Google Ads", logo: "google-ads", kind: "Ads", blurb: "Campaigns, keywords, search terms and products, with up to 4 years of history.",
    title: "See what Google Ads really brings in", lead: "Every campaign, keyword, search term and Shopping product, next to the orders and profit it should be paying for.",
    description: "Connect Google Ads to getmatics to see campaigns, keywords, search terms and Shopping products next to real store sales. Read-only, up to 4 years of history.",
    brings: [["Campaigns of every type", "Search, Shopping, Performance Max, Display and more, down to ad group and ad."], ["Keywords and search terms", "What you bid on, and what people really typed."], ["Shopping products", "Clicks, spend and conversions for each item."], ["Devices, countries and hours", "Where and when your ads work."]],
    facts: [["6 hours", "between updates"], ["4 years", "of history at most"], ["Read-only", "campaigns can’t be changed"]],
    asks: ["Which search terms spent money and never sold?", "Which campaigns are held back by their budget?", "Is mobile or desktop cheaper per conversion?"],
    hero: "terms", row: { mock: "capped", title: "Spot campaigns that run dry", text: "Good campaigns that use up their budget early are flagged as room to grow." },
    steps: pick("Google Ads"), faq: [{ q: "Does it work with a manager account?", a: "Yes. Sign in with your manager account and choose which ad accounts to import." }, { q: "Why older months as totals?", a: "Google keeps daily figures for about three years. Anything older is imported as monthly totals." }, open], related: ["meta-ads", "shopify", "chatgpt"],
  },
  {
    slug: "meta-ads", name: "Meta Ads", logo: "meta", kind: "Ads", blurb: "Facebook and Instagram campaigns, ad sets and ads, with up to 37 months of history.",
    title: "Facebook and Instagram ads, checked against real sales", lead: "See campaigns, ad sets and ads beside Google Ads and your store, with Facebook and Instagram together or apart.",
    description: "Connect Meta Ads to getmatics to compare Facebook and Instagram campaigns with Google Ads and your store sales. Read-only, up to 37 months of history.",
    brings: [["Campaigns, ad sets and ads", "Spend, impressions, link clicks and results for each."], ["Facebook and Instagram split", "See the two together or compare them."], ["The results you choose", "Purchases, leads or another event, set for each ad account."], ["Devices, countries and placements", "Where your ads are seen and what it costs."]],
    facts: [["6 hours", "between updates"], ["37 months", "of history at most"], ["Read-only", "ads can’t be changed"]],
    asks: ["Is Instagram cheaper than Facebook for us?", "Which ad set should I stop first?", "How much did Meta spend against total sales?"],
    hero: "platforms", row: { mock: "campaigns", title: "Advantage+ next to everything else", text: "Rank all campaigns by spend or return, whatever platform they run on." },
    steps: pick("Meta Ads"), faq: [{ q: "Can I connect client accounts from a business portfolio?", a: "Yes. Ad accounts shared with you through a business portfolio appear in the list." }, { q: "Is my Meta data sent to an AI model?", a: "Not by getmatics AI: questions about Meta ads are answered without one. If you connect ChatGPT or Claude, that assistant receives the figures your question needs." }, open], related: ["google-ads", "shopify", "claude"],
  },
  {
    slug: "shopify", name: "Shopify", logo: "shopify", kind: "Store", blurb: "Orders, refunds, products and cost per item, updated every 30 minutes.",
    title: "Turn Shopify sales into a profit figure", lead: "Orders, refunds and product costs come in every 30 minutes. Add your ads and you can see what each day left you.",
    description: "Connect Shopify to getmatics to see net sales, product margins, new customers and estimated profit after ad spend. Read-only, no customer details stored.",
    brings: [["Orders and refunds", "Net sales after discounts, by day and channel."], ["Products and variants", "Units, sales and margin for each."], ["Cost per item", "Read from Shopify, used for profit."], ["New and returning customers", "Counted by number only. No names or emails."]],
    facts: [["30 min", "between order updates"], ["4 years", "of history at most"], ["Read-only", "your store can’t be changed"]],
    asks: ["Did we make money in November after ads?", "Which products make the most gross profit?", "How many customers came back this month?"],
    hero: "profit", row: { mock: "products", title: "Margin next to popularity", text: "Find the products worth advertising, not only the ones that sell." },
    steps: [["Open Integrations", "Create a workspace, choose Shopify and enter your store address."], ["Install in Shopify", "You approve read-only access on Shopify’s own page."], ["Wait a few minutes", "Recent orders arrive first. Older history fills in behind them."]], faq: [{ q: "Do you store customer names or emails?", a: "No. A customer is kept only as Shopify’s number, to tell new from returning." }, { q: "Are test orders counted?", a: "Not unless you turn them on for that store." }, { q: "Can I connect more than one store?", a: "Yes, in the same workspace or in separate ones. Different currencies are kept apart." }], related: ["google-ads", "meta-ads", "google-analytics"],
  },
  {
    slug: "google-analytics", name: "Google Analytics 4", logo: "google-analytics", kind: "Website", blurb: "Visits, channels, landing pages and key events, with up to 4 years of history.",
    title: "Google Analytics you’ll actually open", lead: "Visits, channels and landing pages in a view you can read in a minute, on the same dates as your ads and sales.",
    description: "Connect Google Analytics 4 to getmatics to see visits, channels, landing pages and key events next to ad spend and store sales. Read-only.",
    brings: [["Visits and new visitors", "With engagement, by day."], ["Channels and sources", "Paid, unpaid, direct, email and social."], ["Landing pages", "Where people arrive and what they do next."], ["Key events and purchases", "As your Google Analytics tags record them."]],
    facts: [["6 hours", "between updates"], ["4 years", "of history at most"], ["Totals only", "no individual visitors"]],
    asks: ["Which landing pages lose people?", "Did more people visit after the sale started?", "How much traffic comes from email?"],
    hero: "channels", row: { mock: "overview", title: "Beside your sales", text: "A quiet day in the store makes more sense when you can see the traffic." },
    steps: pick("Google Analytics 4"), faq: [{ q: "Do I need to change my tracking?", a: "No. getmatics reads the property you already have." }, { q: "Why is revenue different from Shopify?", a: "Analytics records what your tags see, and some visitors block them. For sales, trust Shopify." }, open], related: ["google-search-console", "google-ads", "shopify"],
  },
  {
    slug: "google-search-console", name: "Google Search Console", logo: "google-search-console", kind: "Website", blurb: "Unpaid searches, clicks and positions, with up to 16 months of history.",
    title: "See the searches that find you for free", lead: "Which words bring people from Google without an ad, which page they land on, and how high you appear.",
    description: "Connect Google Search Console to getmatics to see top queries, pages, clicks and average position next to your paid search. Read-only.",
    brings: [["Searches", "The words people typed before they clicked."], ["Pages", "Which ones Google sends visitors to."], ["Clicks and times shown", "How often you appear, and how often it pays off."], ["Average position", "Whether you’re moving up or down."]],
    facts: [["6 hours", "between checks"], ["16 months", "of history at most"], ["Read-only", "your site can’t be changed"]],
    asks: ["What do people search before they find us?", "Which pages lost clicks this month?", "Do we pay for searches we already rank for?"],
    hero: "queries", row: { mock: "terms", title: "Compare with what you pay for", text: "Put unpaid searches next to paid search terms and see where they overlap." },
    steps: pick("Search Console"), faq: [{ q: "Why are the last days missing?", a: "Google publishes search figures two to three days late. getmatics shows them as soon as they’re available." }, { q: "Do I have to verify my site?", a: "Your site needs to be in Search Console already, and you need access to it." }, open], related: ["google-analytics", "google-ads", "claude"],
  },
  {
    slug: "chatgpt", name: "ChatGPT", logo: "openai", kind: "Assistant", blurb: "Ask about your ads, sales and website inside ChatGPT.",
    title: "Ask ChatGPT about your own numbers", lead: "Connect getmatics and ChatGPT can look up your campaigns, orders and traffic while you talk.",
    description: "Connect getmatics to ChatGPT as an MCP server and ask about your ads, store sales, website and search performance. Read-only and limited to one workspace.",
    brings: [["Ads", "Spend, conversions, campaigns, search terms and products."], ["Store", "Sales, orders, best sellers and estimated profit."], ["Website and search", "Channels, landing pages, queries and positions."], ["Goals and insights", "What’s on track, and what to fix first."]],
    facts: [["One", "workspace per connection"], ["Read-only", "it can’t change anything"], ["Pro", "plan needed in getmatics"]],
    asks: ["Where am I wasting ad spend?", "Write a summary of last month for my client", "Which three campaigns should I look at first?"],
    hero: "assistants", row: { mock: "consent", title: "You choose what it sees", text: "One workspace, approved by you, and removed whenever you like." },
    steps: [["Add a custom MCP server", "In ChatGPT, on a plan that allows it, add https://mcp.getmatics.com/mcp with OAuth sign-in."], ["Sign in to getmatics", "Pick the workspace ChatGPT may read and press Allow."], ["Ask away", "Start with “How did my ads do last month?”"]], faq: [{ q: "Is getmatics in ChatGPT’s plugin directory?", a: "Not yet. Until it’s listed, add it as a custom MCP server. The steps are in the <a href=\"https://getmatics.com/docs/\">documentation</a>." }, { q: "What does ChatGPT receive?", a: "Only the figures needed for your question, from the workspace you picked." }, { q: "Can it change my campaigns?", a: "No. Every tool only reads." }], related: ["claude", "google-ads", "shopify"],
  },
  {
    slug: "claude", name: "Claude", logo: "claude", kind: "Assistant", blurb: "Ask about your ads, sales and website inside Claude.",
    title: "Ask Claude about your own numbers", lead: "Add getmatics as a connector and Claude can read your campaigns, orders and traffic, on the web, desktop and phone.",
    description: "Add getmatics to Claude as a custom connector and ask about your ads, store sales, website and search performance. Read-only and limited to one workspace.",
    brings: [["Ads", "Spend, conversions, campaigns, search terms and products."], ["Store", "Sales, orders, best sellers and estimated profit."], ["Website and search", "Channels, landing pages, queries and positions."], ["Goals and insights", "What’s on track, and what to fix first."]],
    facts: [["One", "workspace per connection"], ["Read-only", "it can’t change anything"], ["Pro", "plan needed in getmatics"]],
    asks: ["Am I really making money?", "Compare this quarter with the last one", "Draft a plan to lower my cost per lead"],
    hero: "assistants", row: { mock: "consent", title: "You choose what it sees", text: "One workspace, approved by you, and removed whenever you like." },
    steps: [["Add a custom connector", "In Claude, open Customize, then Connectors, and paste https://mcp.getmatics.com/mcp."], ["Sign in to getmatics", "Pick the workspace Claude may read and press Allow."], ["Ask away", "Turn the connector on from the + menu in a chat and ask."]], faq: [{ q: "Which Claude plans work?", a: "Custom connectors work on Free, Pro and Max. On Team and Enterprise an owner adds getmatics for the organization first." }, { q: "Does it work in Claude Code?", a: "Yes. The command is in the <a href=\"https://getmatics.com/docs/\">documentation</a>." }, { q: "Can it change my campaigns?", a: "No. Every tool only reads." }], related: ["chatgpt", "google-ads", "shopify"],
  },
];
