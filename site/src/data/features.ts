// Feature and solution pages: one entry is one page (pages/features/[slug].astro, pages/solutions/[slug].astro).
// Copy rules: only what the app does today, "estimated profit", no invented customers or results.
export type Row = { title: string; text: string; ticks?: string[]; mock: string };
export type Page = {
  slug: string; name: string; title: string; lead: string; description: string; mock: string;
  cardsTitle: string; cards: [string, string, string][]; rows: Row[]; faq: { q: string; a: string }[];
  related: string[]; cta: { title: string; text: string }; blurb: string; tint?: string; pro?: string;
};
const free = "Start on the Free plan. No card needed.";

export const features: Page[] = [
  {
    slug: "profit-tracking", name: "Profit tracking", mock: "profit", blurb: "What you kept after product cost, ads and the fees you enter.",
    title: "Know what you kept, not just what you sold",
    lead: "Sales can grow while profit shrinks. getmatics takes product cost, ad spend and your other costs off your Shopify sales, every day, and shows what is left.",
    description: "See estimated profit for your Shopify store after product cost, ad spend, payment fees, courier and fixed costs, with the sum behind every figure.",
    cardsTitle: "One figure you can check yourself",
    cards: [["coins", "Starts with real orders", "Net sales come from Shopify, after discounts and refunds. Not from what an ad platform claims."], ["tag", "Uses your product costs", "The cost per item you keep in Shopify is read automatically, for each variant."], ["megaphone", "Takes off every ad dollar", "Google Ads and Meta Ads spend are subtracted together, whether or not the ad worked."]],
    rows: [
      { mock: "costs", title: "Add the costs Shopify doesn’t know", text: "Payment fees, courier and monthly bills eat into every order. Enter them once and they come off your profit from the date you choose.", ticks: ["Payment fee as a percentage plus a fixed amount", "Average courier cost per order", "Rent, salaries and tools as a monthly figure"] },
      { mock: "products", title: "Find the products that carry you", text: "A best seller with a thin margin can earn less than a quiet one. Sales, units and margin sit side by side so you can push the right product.", ticks: ["Ranked by sales, units or gross profit", "Margin shown when Shopify has a cost for the item"] },
      { mock: "platforms", title: "See what the ads really cost you", text: "Ad platforms report the sales they take credit for. getmatics compares total ad spend with total store sales, so two platforms can’t both claim the same order." },
    ],
    faq: [{ q: "Is this my accounting profit?", a: "No. It is an estimate for running the business day to day. It covers the costs you enter and those in Shopify, and it doesn’t include tax. Use your accounts for filings." }, { q: "What if some products have no cost in Shopify?", a: "getmatics tells you which ones are missing. You can add the cost in Shopify, or enter an average margin and the figure is marked as a rough estimate." }, { q: "What happens to costs I don’t enter?", a: "They are listed as “not included”. A blank cost is never counted as zero, so you always know what the figure leaves out." }],
    related: ["fix-this-week", "dashboards", "goals"], cta: { title: "Find out what you kept last month", text: free },
  },
  {
    slug: "fix-this-week", name: "Fix this week", mock: "fixes", tint: "pc--peach", pro: "The full list is part of the Pro plan. Free shows your three most urgent insights.", blurb: "Three actions, ranked by the money at stake, and whether they worked.",
    title: "Three things to fix, in the order that matters",
    lead: "getmatics checks your campaigns, searches and products every day. It then gives you a short list for the week, starting with the one that involves the most money.",
    description: "A weekly list of three marketing fixes ranked by the money at stake, with the evidence behind each and a before-and-after result once you finish it.",
    cardsTitle: "A to-do list with reasons",
    cards: [["target", "Ranked by money", "Each action shows how much ad spend it involves, so you don’t start with the small stuff."], ["eye", "Shows its evidence", "Open the numbers behind any action before you decide. If there is too little data, it says so."], ["check", "Checks the result", "Mark it done and getmatics compares what happened after with what happened before."]],
    rows: [
      { mock: "terms", title: "Stop paying for clicks that never buy", text: "Some searches bring visitors week after week and never bring a sale. They are listed with what they cost you, so blocking them takes a minute." },
      { mock: "capped", title: "Give more room to what works", text: "A good campaign can run out of budget by lunchtime. getmatics spots campaigns that meet your target but stop showing because the daily budget is spent." },
      { mock: "outcome", title: "Learn which fixes pay off", text: "The first result appears after 3 to 14 days, once there is enough data to say something fair. After that you know what to repeat.", ticks: ["Compares equal periods before and after", "Says “too early” instead of guessing", "Keeps a history of what you did"] },
    ],
    faq: [{ q: "Does getmatics make the change for me?", a: "No. It has read-only access. It tells you what to change and why, and you make the change in Google Ads, Meta Ads or Shopify." }, { q: "Is the money shown a guaranteed saving?", a: "No. It is what was already spent on that item in the last 28 days. How much you save depends on what you change." }, { q: "What if I disagree with an action?", a: "Dismiss it and the next one takes its place. You can put it back at any time." }],
    related: ["profit-tracking", "ai-questions", "goals"], cta: { title: "See what’s most urgent in your account", text: "The Free plan shows your three most urgent insights. No card needed." },
  },
  {
    slug: "ai-questions", name: "getmatics AI", mock: "ask", tint: "pc--lilac", blurb: "Ask about your business in plain English and get figures back.",
    title: "Ask your business a question. Get a straight answer.",
    lead: "No filters, no exports, no formulas. Type what you want to know and getmatics AI answers from your own sales and ads, with the figures it used.",
    description: "getmatics AI answers plain-English questions about your sales, ads and goals from your own data, with the figures it used and suggested follow-up questions.",
    cardsTitle: "Answers you can act on",
    cards: [["spark", "Built on your figures", "It reads the same numbers as your dashboard for the period you picked. It doesn’t guess them."], ["chat", "Remembers the thread", "Ask “why?” or “and last month?” and it knows what you were talking about."], ["shield", "Careful with your data", "Customer names, emails and addresses are never imported, so they can’t be sent anywhere."]],
    rows: [
      { mock: "ask", title: "Start with a suggestion or your own words", text: "“What needs my attention this week?” and “Which campaigns are wasting money?” are one click away. After each answer you get sensible next questions." },
      { mock: "overview", title: "There’s a summary before you ask", text: "The main pages open with a short written summary: what changed, what it cost, and what to look at first. Often that already answers the question." },
      { mock: "assistants", title: "Prefer ChatGPT or Claude? Ask there.", text: "The same numbers can answer you inside the assistant you already use, so you can mix them with your own notes and plans." },
    ],
    faq: [{ q: "How many questions can I ask?", a: "The Free plan includes 5 question credits a week, and one question uses one credit. The Pro plan covers daily use." }, { q: "Which AI model answers?", a: "Google’s Gemini, used as a paid service: Google doesn’t train its models on what is sent. Meta Ads, Google Analytics and Search Console figures are never sent to it. getmatics answers those questions itself." }, { q: "Can it be wrong?", a: "Yes, AI can make mistakes, so check important figures. The numbers behind each answer are on your dashboard for the same dates." }],
    related: ["chatgpt-and-claude", "fix-this-week", "dashboards"], cta: { title: "Ask your first question today", text: "The Free plan includes 5 questions a week." },
  },
  {
    slug: "chatgpt-and-claude", name: "ChatGPT and Claude", mock: "assistants", tint: "pc--lilac", pro: "Connecting an assistant is part of the Pro plan.", blurb: "Your real numbers inside the assistant you already use.",
    title: "Your numbers, inside ChatGPT and Claude",
    lead: "Connect getmatics once. From then on your assistant can look up your ads, sales and website figures while you talk, instead of asking you to paste a spreadsheet.",
    description: "Connect getmatics to ChatGPT or Claude over MCP and ask about your ads, store sales, website traffic and search performance. Read-only, one workspace at a time.",
    cardsTitle: "A connection you control",
    cards: [["lock", "Read-only", "The assistant can look things up. It can’t change a campaign, a budget or a product."], ["grid", "One workspace at a time", "You pick which business it may read when you connect. The others stay private."], ["plug", "Stop any time", "Remove the connection in getmatics or in the assistant, and access ends."]],
    rows: [
      { mock: "consent", title: "Connect in about a minute", text: "Add getmatics in the assistant, sign in, choose a workspace and press Allow. No keys to copy and nothing to install.", ticks: ["Works in ChatGPT on plans that allow custom MCP servers", "Works in Claude on the web, desktop and phone", "Works in Claude Code"] },
      { mock: "queries", title: "Everything you connected is there", text: "Ask about campaigns, search terms, orders, best sellers, website channels and unpaid Google searches in the same conversation." },
      { mock: "campaigns", title: "Turn an answer into work", text: "Ask for the three weakest campaigns, then have the assistant draft new ad text or a note to your client from the same figures." },
    ],
    faq: [{ q: "How do I add getmatics to Claude or ChatGPT?", a: "The steps for each plan are in the <a href=\"https://getmatics.com/docs/\">documentation</a>. You need the address https://mcp.getmatics.com/mcp and your getmatics sign-in." }, { q: "Who in my team can connect an assistant?", a: "Owners, admins, managers and analysts. People invited as viewers can’t." }, { q: "Does Gemini work too?", a: "Not as a connected assistant yet. Gemini already answers the questions you ask inside getmatics." }],
    related: ["ai-questions", "dashboards", "profit-tracking"], cta: { title: "Give your assistant the real numbers", text: "Create a workspace, connect an account, then add ChatGPT or Claude." },
  },
  {
    slug: "dashboards", name: "Dashboards", mock: "overview", blurb: "Sales, ads, website and search on the same dates.",
    title: "The whole business on the same dates",
    lead: "Pick a period once. Sales, ad spend, website visits and Google searches all follow it, compared with the period before or the same time last year.",
    description: "Dashboards for Shopify sales, Google Ads, Meta Ads, Google Analytics 4 and Search Console that share one date range, with comparisons, campaign detail and exports.",
    cardsTitle: "Ready the moment your data arrives",
    cards: [["clock", "Nothing to build", "The pages are already laid out for a store or an advertiser. No widgets to drag around."], ["chart", "Always compared", "Every figure shows its change against the previous period or last year."], ["down", "Go as deep as you like", "From campaign to ad group, keyword, search term and product, without leaving the page."]],
    rows: [
      { mock: "campaigns", title: "Advertising, down to the search term", text: "See which campaigns, keywords, ads and products earn their budget. Sort by any column and switch between platforms.", ticks: ["Google Ads and Meta Ads in the same tables", "Search terms and Shopping products", "Export charts, and tables as CSV on Pro"] },
      { mock: "products", title: "Sales, straight from your store", text: "Net sales, orders, average order value and new customers, plus the products behind them. Refunds and discounts are already taken off." },
      { mock: "channels", title: "Where your visitors come from", text: "Google Analytics channels and landing pages sit next to the searches people used in Google, so paid and unpaid traffic tell one story." },
    ],
    faq: [{ q: "Can I see more than one account together?", a: "Yes. A workspace can hold several ad accounts and stores. Money in different currencies is shown separately and never added up." }, { q: "Can my team see it?", a: "Yes. Invite people as managers, analysts or viewers. A viewer can read the dashboards but not change anything." }, { q: "Why do the last few days change?", a: "Ad platforms keep recording conversions for days after a click. getmatics imports recent days again and tells you when they may still move." }],
    related: ["profit-tracking", "goals", "client-reports"], cta: { title: "Replace five tabs with one", text: free },
  },
  {
    slug: "goals", name: "Goals and budgets", mock: "goals", tint: "pc--mint", blurb: "Know mid-month if you’ll reach the target or run over budget.",
    title: "Know on the 15th how the month will end",
    lead: "Set a target for sales, ROAS, leads or ad budget. getmatics shows where you are, where you’re heading, and which goal needs a hand while there is still time.",
    description: "Set monthly goals for sales, ROAS, cost per lead and ad budget. getmatics tracks progress daily and projects where the month will end.",
    cardsTitle: "Targets that do something",
    cards: [["target", "Set it in your words", "Sales, return on ad spend, cost per lead, number of leads or a monthly ad budget."], ["chart", "See the projection", "Today’s pace is carried to the end of the month, so a miss is a warning and not a surprise."], ["bulb", "Sharper advice", "Once a target is set, campaigns are judged against it instead of your account average."]],
    rows: [
      { mock: "goals", title: "On track, at risk or off track", text: "Each goal has a plain status and the figure behind it. If something can’t be measured yet, it tells you what’s missing instead of showing zero." },
      { mock: "leads", title: "Count what matters to you", text: "Not every conversion is a customer. Say which ones are purchases, calls, forms or sign-ups, and cost per lead only counts real leads." },
      { mock: "capped", title: "Catch budget trouble both ways", text: "Overspending is one problem. A strong campaign that runs out by 2 pm is another. Both show up before the month is over." },
    ],
    faq: [{ q: "Can I set goals without a store?", a: "Yes. Goals for ROAS, cost per lead, number of leads and ad budget only need an ad account. A sales goal needs Shopify." }, { q: "How often is progress updated?", a: "Whenever new data arrives: every 30 minutes for Shopify orders and every 6 hours for ads." }, { q: "Can each client have different goals?", a: "Yes. Goals belong to a workspace, and each client has its own." }],
    related: ["fix-this-week", "dashboards", "agency-overview"], cta: { title: "Set this month’s target", text: free },
  },
  {
    slug: "client-reports", name: "Client reports", mock: "report", tint: "pc--mint", pro: "Client reports are part of the Pro plan.", blurb: "A monthly report with your logo, ready to edit and save as PDF.",
    title: "The monthly report, done before your coffee",
    lead: "Choose a client and a month. getmatics writes the summary, fills in the charts and puts your logo on top. You add the part only you can: what happens next.",
    description: "Create a branded monthly client report from Shopify, Google Ads, Meta Ads, Google Analytics and Search Console data, edit the text and save it as a PDF.",
    cardsTitle: "Looks like you made it, because you did",
    cards: [["palette", "Your brand on every page", "Your agency’s logo, color, name and contact details. The PDF never mentions getmatics."], ["pencil", "Words you can change", "The summary is written from the month’s figures. Rewrite any line before it goes out."], ["file", "One click to PDF", "Save it and send it from your own email, the way your clients are used to."]],
    rows: [
      { mock: "report", title: "All five sources in one report", text: "Sales, ads, website visits and Google searches in the same document. Sources a client hasn’t connected are simply left out.", ticks: ["Sales and best-selling products", "Results by platform and campaign", "Visits by channel and top searches"] },
      { mock: "branding", title: "Set your brand once", text: "Upload a logo, pick a color and add a contact. Every report for every client uses it from then on." },
      { mock: "clients", title: "Start from your client list", text: "Each client on the agency overview has a report button. Work down the list at the start of the month and you’re done." },
    ],
    faq: [{ q: "Does getmatics email the report to my client?", a: "No. You save the PDF and send it yourself, so nothing reaches a client before you’ve read it." }, { q: "Can a client see drafts?", a: "No. Clients invited as viewers can’t open the report page." }, { q: "Which months can I report on?", a: "Any month that has been imported. Most sources allow several years of history." }],
    related: ["agency-overview", "dashboards", "goals"], cta: { title: "Make next month’s report the easy one", text: "Connect a client and open their first report." },
  },
  {
    slug: "agency-overview", name: "Agency overview", mock: "clients", blurb: "Every client on one page, and which ones need you.",
    title: "See which client needs you today",
    lead: "Open getmatics in the morning and see which client had a bad week, who is over budget and whose connection dropped, before they write to you.",
    description: "One page for all your clients: spend, goals, alerts and connection status, with a separate workspace, team and report for each client.",
    cardsTitle: "Made for more than one client",
    cards: [["users", "Who needs you", "Filter to the clients with alerts, missed goals or a broken connection."], ["lock", "Clients stay apart", "Each client has a separate workspace with its own accounts, goals, people and history."], ["plug", "One Google login", "Connect your manager account once and pick the right ad accounts for each client."]],
    rows: [
      { mock: "clients", title: "Your morning, sorted", text: "Spend this month, the figure that matters for that client, goals on track and when data last arrived. One click leaves only the clients that need attention." },
      { mock: "roles", title: "Give each person the right view", text: "Colleagues can manage or analyse. Clients can look at their dashboards without seeing internal pages or anyone else’s data.", ticks: ["Manager, analyst, viewer and client viewer", "Invite by email, remove in one click"] },
      { mock: "report", title: "Close the month from the same page", text: "Every client has a report button. The report carries your brand and the text is yours to edit." },
    ],
    faq: [{ q: "How is it priced for agencies?", a: "Per client workspace. The Free plan covers one workspace, and each paid workspace includes everything. See <a href=\"/pricing/\">pricing</a>." }, { q: "Can clients log in?", a: "Yes. Invite them as client viewers. They see their own dashboards only." }, { q: "What if clients use different currencies?", a: "Each client is shown in its own currency. Totals are grouped by currency and never mixed." }],
    related: ["client-reports", "goals", "chatgpt-and-claude"], cta: { title: "Bring your clients into one view", text: "Start with one client on the Free plan." },
  },
];

export const solutionPages: Page[] = [
  {
    slug: "online-stores", name: "Online stores", mock: "profit", blurb: "See profit, not just sales, for your Shopify store.",
    title: "Your store is busy. Is it making money?",
    lead: "Shopify shows what you sold. Google and Meta show what they think they sold. getmatics puts them together and tells you what was left for you.",
    description: "For Shopify store owners: estimated profit after product cost and ads, best products by margin, and a weekly list of what to fix.",
    cardsTitle: "What store owners check first",
    cards: [["coins", "Profit today", "Sales minus product cost, ads and the fees you enter, updated through the day."], ["tag", "Products worth pushing", "Which items sell, which earn, and which only look popular."], ["users", "What a customer costs", "All ad spend divided by new customers, counted from real orders."]],
    rows: [
      { mock: "fixes", title: "Know where to start on Monday", text: "You don’t need to learn Google Ads to stop wasting money on it. getmatics lists the three things worth doing this week in plain language." },
      { mock: "platforms", title: "Settle the Google versus Meta question", text: "Both platforms can claim the same order. getmatics keeps their figures apart and compares total ad spend with what your store really sold." },
      { mock: "ask", title: "Ask, like you’d ask a marketer", text: "“Did we make money on tents?” “Why was Tuesday slow?” Type it and get an answer from your own numbers." },
    ],
    faq: [{ q: "Do I need product costs in Shopify?", a: "They make profit accurate. Without them you can enter an average margin and see a rough estimate, clearly marked." }, { q: "Does getmatics see my customers’ details?", a: "No. Names, emails, phone numbers and addresses are never requested or stored." }, { q: "Will it slow down my store?", a: "No. It adds nothing to your storefront. It reads orders and products in the background." }],
    related: ["profit-tracking", "fix-this-week", "ai-questions"], cta: { title: "See what your store kept last month", text: free },
  },
  {
    slug: "agencies", name: "Marketing agencies", mock: "clients", blurb: "Run every client from one place.",
    title: "Spend the hour on the client, not the report",
    lead: "See every client’s results in one place, spot problems early, and send a branded report without copying a single number.",
    description: "For marketing agencies: a client overview, separate workspaces and roles, branded monthly reports, and answers in ChatGPT or Claude.",
    cardsTitle: "What changes for your team",
    cards: [["eye", "No surprises", "Falling conversions, budget trouble and broken connections show up on your page."], ["file", "Reports in minutes", "Written from the month’s figures, with your logo. You edit and send."], ["lock", "Clean separation", "Each client has its own workspace, so nobody sees the wrong numbers."]],
    rows: [
      { mock: "report", title: "Reports that show the money", text: "Clients care about sales more than clicks. When a client connects Shopify, ad spend sits next to real orders in the same report." },
      { mock: "roles", title: "Colleagues in, clients in, on your terms", text: "Give the team what they need to work and give clients a tidy view of their own results." },
      { mock: "assistants", title: "Prepare for a call in one question", text: "Ask ChatGPT or Claude what changed for a client this month and walk in with the three points that matter." },
    ],
    faq: [{ q: "Can I use my Google Ads manager account?", a: "Yes. Connect it once, then choose which ad accounts belong to which client." }, { q: "Is the report white-label?", a: "Yes. The PDF carries your logo, color and contact details, and getmatics isn’t mentioned. The app itself keeps the getmatics name." }, { q: "What does it cost for ten clients?", a: "Each paid workspace has the same price. Use the calculator on the <a href=\"/pricing/\">pricing page</a>." }],
    related: ["agency-overview", "client-reports", "chatgpt-and-claude"], cta: { title: "Set up your first client today", text: "One client workspace is free." },
  },
  {
    slug: "paid-ads", name: "Paid ads teams", mock: "platforms", blurb: "Google and Meta Ads side by side.",
    title: "Google and Meta, judged by the same rules",
    lead: "Compare campaigns across both platforms, find the spend that brings nothing, and check the result against orders instead of platform claims.",
    description: "For PPC and paid social teams: Google Ads and Meta Ads side by side, wasted spend, budget limits and results checked against store orders.",
    cardsTitle: "Less clicking, more deciding",
    cards: [["search", "Waste, listed", "Search terms, products and campaigns that spend without converting, with the amount."], ["scale", "Fair comparisons", "Campaigns are judged on your target, and only once they have enough data."], ["clock", "Budget limits", "See which good campaigns stop showing early because the budget runs out."]],
    rows: [
      { mock: "campaigns", title: "Every campaign type in one table", text: "Search, Shopping, Performance Max, Display and Advantage+ with the same columns. Open any of them down to keyword, ad or product." },
      { mock: "terms", title: "Your next negative keywords, collected", text: "Searches with clicks and no conversions are collected for you. Copy the ones you agree with into Google Ads." },
      { mock: "outcome", title: "Prove the change worked", text: "Mark a fix as done and getmatics measures the days after it against the days before." },
    ],
    faq: [{ q: "Do you add Google and Meta conversions together?", a: "No. Both can count the same sale, so conversions stay per platform. Spend, clicks and impressions are added up." }, { q: "Which attribution do you use?", a: "Each platform’s own, exactly as it reports it. When Shopify is connected you also see total store sales against total ad spend." }, { q: "Can getmatics edit campaigns?", a: "No. It has read-only access, which also means it can’t break anything." }],
    related: ["fix-this-week", "dashboards", "goals"], cta: { title: "Find the spend that brings nothing", text: free },
  },
  {
    slug: "lead-generation", name: "Lead generation", mock: "leads", blurb: "Cost per real lead, not per conversion.",
    title: "Pay for leads, not for page views",
    lead: "Clinics, builders, schools and service firms don’t sell in a cart. getmatics counts the calls and forms that matter to you and shows what each one cost.",
    description: "For service businesses: count calls, forms and bookings as leads, track cost per lead by campaign and stay within a monthly budget.",
    cardsTitle: "Built around the phone ringing",
    cards: [["phone", "Calls and forms", "Tell getmatics which conversions are real leads. The rest are left out."], ["target", "A target cost per lead", "Set what a lead is worth and see which campaigns meet it."], ["search", "Searches that bring them", "Find the words people use before they contact you, paid and unpaid."]],
    rows: [
      { mock: "goals", title: "Know how the month will end", text: "Leads so far, the pace, and whether the ad budget will last. You see it while you can still change something." },
      { mock: "queries", title: "See what people search for", text: "Search Console shows the unpaid searches that find you. Google Ads shows the paid ones. Together they tell you which services people want." },
      { mock: "clients", title: "Several branches? Keep them apart.", text: "Give each location its own workspace and compare them on one page." },
    ],
    faq: [{ q: "Do I need an online store?", a: "No. An ad account is enough to start. Google Analytics and Search Console add more if you have them." }, { q: "Can it tell a good lead from a bad one?", a: "Not by itself. It counts the conversions you mark as leads. It doesn’t connect to a CRM today." }, { q: "Does it record my phone calls?", a: "No. It reads the number of calls Google Ads reports, never the calls themselves." }],
    related: ["goals", "fix-this-week", "dashboards"], cta: { title: "Find out what a lead costs you", text: free },
  },
];
