// One place for the names, texts and links that every page and the JSON-LD use.
export const SITE = {
  name: "getmatics",
  url: "https://getmatics.com",
  appUrl: "https://app.getmatics.com",
  description:
    "AI analytics for Google Ads and Shopify: see what is working, what is wasting spend, and ask about your numbers in ChatGPT or Claude.",
  logo: "/icon.svg",
};

// false = every page says noindex (the preview on new.getmatics.com).
// Set SITE_INDEXABLE=true when the site moves to getmatics.com (docs/marketing-site.md).
export const INDEXABLE = import.meta.env.SITE_INDEXABLE === "true";
