# getmatics marketing site

Static site for getmatics.com, built with [Astro](https://astro.build): every page is
plain pre-rendered HTML that reads fine without JavaScript, which keeps it fast and easy
for search engines and AI assistants to read. Scripts only add the menus and movement.

- Pages: `src/pages/` (a file `about.astro` becomes `/about/`)
- Texts of the feature and solution pages: `src/data/features.ts`; integration pages:
  `src/data/integrations.ts`; the comparison table: `src/data/compare.ts`. Adding an entry adds a page.
- Menus and footer links: `src/data/nav.ts`
- Prices: `src/pages/pricing.astro` (must match `docs/billing.md`)
- Product pictures, drawn in HTML with one set of sample figures: `src/components/Mock.astro`,
  and the home dashboard in `src/components/Hero.astro`. The figures must agree everywhere.
- Shared head and JSON-LD: `src/layouts/Base.astro`; colors and layout: `src/styles/`
- Movement: `src/scripts/`, built on [Motion](https://motion.dev); all of it stops for people
  who ask their device for reduced motion
- `public/robots.txt`, `public/llms.txt`: copied as they are
- The sitemap is made on each build

On the server it runs as the `site` service in `deploy/prod/compose.yml`; see
`docs/marketing-site.md` for updating it and for the later move to getmatics.com.

Locally (optional, needs Node 22): `npm install`, then `npm run dev`.
