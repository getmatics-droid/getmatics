// Facts checked against Google Ads and Shopify help pages (December 2026). Shopify can show ad cost through
// Google's channel app, and both report gross profit, so keep the wording this precise.
export const compare = [
  { q: "What did I spend on ads?", ads: ["$8,609", "Google’s campaigns only"], shop: ["Not on its own", "Available if you connect Google’s sales channel app"], gm: ["$11,709", "Google and Meta Ads together, next to the sales they have to pay for"] },
  { q: "What did my store sell?", ads: ["$20,490", "The conversion value Google credits to its ads"], shop: ["$48,293", "Every order, after discounts and refunds"], gm: ["$48,293", "Your Shopify sales, with each platform’s own figure kept separate"] },
  { q: "What is left after product cost?", ads: ["Only for ad sales", "If you set up cart data and costs"], shop: ["$29,893", "Gross profit, for items with a cost"], gm: ["$29,893", "The same costs, read from Shopify"] },
  { q: "What did a new customer cost?", ads: ["$26.01", "Per conversion, new or returning customer"], shop: ["318", "New customers, counted from orders"], gm: ["$36.82", "All ad spend divided by new customers"] },
  { q: "Did I make money after ads?", ads: ["Doesn’t say", "Its gross profit leaves out ad spend"], shop: ["Doesn’t say", "Its gross profit leaves out ad spend"], gm: ["$18,184", "Estimated profit after product cost and ads"] },
];
