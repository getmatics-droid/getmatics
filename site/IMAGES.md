# Home page images

The home page has four places waiting for a picture. Until a file is there, the page shows a
dashed placeholder with the image's number, size and a short brief.

To add one: save the file in `site/public/images/` under the name below (`.webp` is best;
`.png` or `.jpg` also work), commit it, then on the server run
`git pull && docker compose -f deploy/prod/compose.yml up -d --build site`.
No code change is needed; the build swaps the placeholder for the picture.

General rules for every image:

- Use the sample workspace ("Northwind Outdoor (sample)") or made-up data. No real client
  names, emails, store addresses or account IDs.
- No browser bar, no desktop, no mouse pointer. Crop to the app itself.
- Export at the size given (it is 2x for sharp screens). Keep each file under about 400 KB.
- Numbers on the page say Google Ads and Shopify are live and Meta Ads, GA4 and Search Console
  are coming soon. Pictures should not show a Meta Ads, GA4 or Search Console connection as working.

| # | File name | Where | Size and ratio | What it should show |
|---|---|---|---|---|
| 1 | `hero-overview.webp` | Hero, under the headline | 2560 × 1440 px, 16:9 | The getmatics Overview page in light theme: sales, ad spend and ROAS cards on top, the revenue trend chart and the first two insights. This is the most important picture on the page. Keep the top 60% of the picture the most interesting part; the bottom can fade out. |
| 2 | `chatgpt-answer.webp` | Dark "inside ChatGPT" section | 1600 × 1200 px, 4:3 | A ChatGPT conversation: the question "Where am I wasting ad spend?" and the getmatics answer with a small table of keywords and amounts. Crop to the chat area. It sits on a dark navy band, so ChatGPT's dark mode looks best. |
| 3 | `agency-overview.webp` | "Analytics for owners and agencies" | 1600 × 1200 px, 4:3 | The agency overview: four or five client workspaces with status (needs attention, on track) and spend. Made-up client names only. |
| 4 | `closing-sky.webp` | Background of the closing call and footer | 2880 × 1400 px, wide | A calm, soft blue sky or abstract gradient with light clouds or haze. No text, no product. Keep the left half quiet because the headline sits there, and keep it light so dark text stays readable. |
| – | `share.jpg` (in `site/public/`, replaces the current one) | Link preview on social sites, Slack, WhatsApp | 1200 × 630 px | The getmatics logo, the line "AI analytics for Google Ads and Shopify" and a crop of image 1. Text large enough to read as a small thumbnail. |

Optional: a 2-minute demo video. When it exists, send the link and the "See how it works"
button can open it.
