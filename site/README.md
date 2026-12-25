# getmatics marketing site

Static site for getmatics.com, built with [Astro](https://astro.build): every page is
plain pre-rendered HTML with no JavaScript unless a page asks for it, which keeps it
fast and easy for search engines and AI assistants to read.

- Pages: `src/pages/` (a file `about.astro` becomes `/about/`)
- Shared head, JSON-LD and footer: `src/layouts/Base.astro`
- Names, texts and links: `src/site.ts`
- `public/robots.txt`, `public/llms.txt`: copied as they are
- The sitemap is made on each build

On the server it runs as the `site` service in `deploy/prod/compose.yml`; see
`docs/marketing-site.md` for updating it and for the later move to getmatics.com.

Locally (optional, needs Node 22): `npm install`, then `npm run dev`.
