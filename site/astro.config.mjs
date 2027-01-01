// Marketing site for getmatics.com. Pre-rendered HTML, no JavaScript by default.
import { defineConfig } from "astro/config";
import sitemap from "@astrojs/sitemap";

export default defineConfig({
  // The public address, for canonical links and the sitemap.
  site: "https://getmatics.com",
  trailingSlash: "always",
  build: { format: "directory" },
  integrations: [sitemap()],
});
