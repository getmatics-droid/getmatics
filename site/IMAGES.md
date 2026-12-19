# Home page pictures

The product pictures on the home page are not image files. They are small copies of the app built
in HTML, with sample data from the Northwind Outdoor demo workspace, and a cursor clicks through
them (`public/js/home.js`). Each one has a pause button and stays still for visitors who turn
animations off.

| Where | What moves |
|---|---|
| Hero | The Overview: the date range switches to 7 days and the numbers update, an insight opens with its evidence, a question is typed and answered. |
| One intelligent workspace | The cursor clicks through the 4 tabs. Visitors can click the tabs themselves, which stops the tour. |
| Connect your data | Each source is clicked in turn and the card under the diagram says what it brings and whether it is live. |
| ChatGPT | A question is typed, getmatics is called, and the answer appears with a table. Two questions alternate. |
| Agencies | The list is filtered to "Needs attention" and one client is opened. |

## Your own dashboard screenshots (optional)

Each workspace tab can show a real screenshot in place of the drawn dashboard. The intelligence
summary on the right stays. Save the file in `site/public/images/`, commit it and rebuild:

| Tab | File name | Size |
|---|---|---|
| Business overview | `workspace-overview.webp` | about 2000 × 1500 px |
| Marketing | `workspace-marketing.webp` | about 2000 × 1500 px |
| Organic growth | `workspace-organic.webp` | about 2000 × 1500 px |
| Profit & reports | `workspace-reports.webp` | about 2000 × 1500 px |

`.png` and `.jpg` also work. Use the sample workspace or made-up data, with no real client names,
emails or account IDs, and crop to the app without the browser bar. Don't show Meta Ads, GA4 or
Search Console as connected until they are live.

## Link preview

`site/public/share.jpg`, 1200 × 630 px: the image shown when the site is shared on social sites,
Slack or WhatsApp.

## Updating the server

```
cd ~/getmatics && git pull && docker compose -f deploy/prod/compose.yml up -d --build site
```
