// Marketing site for getmatics.com. Pre-rendered HTML, no JavaScript by default.
import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";

export default defineConfig({
  // Always the final public address, also while the preview runs on
  // new.getmatics.com: canonical links and the sitemap point here.
  site: "https://getmatics.com",
  trailingSlash: "always",
  build: { format: "directory" },
  integrations: [sitemap()],
});
