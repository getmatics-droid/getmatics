/*
 * Who runs getmatics, for the Privacy Policy, Terms of Service and Support pages.
 * The ChatGPT plugin directory and Google's OAuth verification both require these
 * pages on the product's own domain. Fill in the empty values before going live:
 * while any is empty, the pages show a "draft" notice.
 */

export const LEGAL = {
  product: "getmatics",
  // The person or company that operates getmatics (must match the verified
  // developer identity on the OpenAI Platform).
  operator: "Getmatics",
  // Public contact address for support, privacy and deletion requests.
  email: "getmatics@gmail.com",
  // Country or state whose laws govern the Terms, e.g. "Pakistan" or "Delaware, USA".
  jurisdiction: "Pakistan",
  // Date these texts take effect (update when they change).
  effective: "16 December 2026",
};

export const LEGAL_MISSING = (["operator", "email", "jurisdiction", "effective"] as const).filter(
  (k) => !LEGAL[k]
);

export const operatorName = () => LEGAL.operator || "[operator name]";
export const contactEmail = () => LEGAL.email || "[support email]";
