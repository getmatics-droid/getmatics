/*
 * Who runs getmatics, for the Privacy Policy, Terms of Service and Support pages.
 * The ChatGPT plugin directory and Google's OAuth verification both require these
 * pages on the product's own domain. Fill in the empty values before going live:
 * while any is empty, the pages show a "draft" notice.
 */

export const LEGAL = {
  product: "getmatics",
  // The company that operates getmatics (its parent company). Directory listings
  // (Claude, ChatGPT) and Google's OAuth consent screen should name the same company.
  operator: "Ainsol",
  // The registered company that operates getmatics (Ainsol is an unregistered
  // name it uses). Shown next to the operator so the pages match the business
  // documents used for Meta Business Verification.
  legalEntity: "Shopify Digital Agency LLC",
  // The operator's website (shown as a link on the legal pages).
  operatorUrl: "https://ainsol.com/",
  // Public contact address for support, privacy and deletion requests.
  email: "getmatics@gmail.com",
  // Country or state whose laws govern the Terms, e.g. "Pakistan" or "Delaware, USA".
  jurisdiction: "the State of Florida, USA",
  // Date these texts take effect (update when they change).
  effective: "23 December 2026",
};

export const LEGAL_MISSING = (["operator", "email", "jurisdiction", "effective"] as const).filter(
  (k) => !LEGAL[k]
);

export const operatorName = () => LEGAL.operator || "[operator name]";
export const contactEmail = () => LEGAL.email || "[support email]";

