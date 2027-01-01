// Header menus and footer links. Docs, support and the legal pages are served by the app.
// The app sends people who are already signed in straight on to their dashboard.
export const APP = "https://app.getmatics.com/signup/";
export const SIGN_IN = "https://app.getmatics.com/login/";
// AI connections in the app: after signing in, or at once for someone already signed in.
export const AI_CONNECT = "https://app.getmatics.com/login/?next=%2Fapp%2F%3Fto%3Dai";
export const ext = {
  docs: "https://getmatics.com/docs/",
  support: "https://getmatics.com/support/",
  privacy: "https://getmatics.com/privacy/",
  terms: "https://getmatics.com/terms/",
};

export type Item = { name: string; text: string; href: string; icon?: string; logo?: string };

export const product: { title: [string, string]; items: Item[] }[] = [
  {
    title: ["See", "your numbers"],
    items: [
      { name: "Profit tracking", text: "What you kept after product cost, ads and fees", href: "/features/profit-tracking/", icon: "coins" },
      { name: "Dashboards", text: "Sales, ads and website on the same dates", href: "/features/dashboards/", icon: "grid" },
      { name: "Goals and budgets", text: "Know mid-month if you’ll hit the target", href: "/features/goals/", icon: "target" },
    ],
  },
  {
    title: ["Decide", "what to do"],
    items: [
      { name: "Fix this week", text: "Three actions, ranked by money at stake", href: "/features/fix-this-week/", icon: "wrench" },
      { name: "getmatics AI", text: "Ask about your business in plain English", href: "/features/ai-questions/", icon: "spark" },
      { name: "ChatGPT and Claude", text: "Your numbers in the assistant you use", href: "/features/chatgpt-and-claude/", icon: "chat" },
    ],
  },
  {
    title: ["Share", "results"],
    items: [
      { name: "Client reports", text: "A monthly PDF with your logo and color", href: "/features/client-reports/", icon: "file" },
      { name: "Agency overview", text: "Every client, and which ones need you", href: "/features/agency-overview/", icon: "users" },
    ],
  },
];

export const solutions: Item[] = [
  { name: "Online stores", text: "See profit, not just sales, for your Shopify store", href: "/solutions/online-stores/", icon: "cart" },
  { name: "Marketing agencies", text: "Run every client from one place", href: "/solutions/agencies/", icon: "users" },
  { name: "Paid ads teams", text: "Google and Meta Ads side by side", href: "/solutions/paid-ads/", icon: "megaphone" },
  { name: "Lead generation", text: "Cost per real lead, not per conversion", href: "/solutions/lead-generation/", icon: "phone" },
];

export const connect: Item[] = [
  { name: "Google Ads", text: "Campaigns, keywords, search terms, products", href: "/integrations/google-ads/", logo: "google-ads" },
  { name: "Meta Ads", text: "Facebook and Instagram campaigns", href: "/integrations/meta-ads/", logo: "meta" },
  { name: "Shopify", text: "Orders, refunds, products and costs", href: "/integrations/shopify/", logo: "shopify" },
  { name: "Google Analytics 4", text: "Visits, channels and landing pages", href: "/integrations/google-analytics/", logo: "google-analytics" },
  { name: "Search Console", text: "Unpaid Google searches and pages", href: "/integrations/google-search-console/", logo: "google-search-console" },
  { name: "ChatGPT", text: "Ask about your data in ChatGPT", href: "/integrations/chatgpt/", logo: "openai" },
  { name: "Claude", text: "Ask about your data in Claude", href: "/integrations/claude/", logo: "claude" },
];

export const resources: Item[] = [
  { name: "Getting started", text: "From sign-up to your first answer", href: "/getting-started/", icon: "flag" },
  { name: "Compare", text: "What each tool can and can’t tell you", href: "/compare/", icon: "scale" },
  { name: "Metrics glossary", text: "ROAS, CPA and the rest, in plain words", href: "/glossary/", icon: "book" },
  { name: "Documentation", text: "Connect assistants and see every tool", href: ext.docs, icon: "file" },
  { name: "Support", text: "Write to us and a person replies", href: ext.support, icon: "chat" },
  { name: "About getmatics", text: "Who makes it and why", href: "/about/", icon: "heart" },
];
