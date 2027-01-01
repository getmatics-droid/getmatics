# Publishing getmatics in the ChatGPT plugin directory

Checked against OpenAI's docs on 11 Dec 2026 ("Submit and maintain your plugin",
"Plugin guidelines", "Authentication"). OpenAI now calls directory entries
**plugins**; a plugin bundles an MCP server ("app") with listing metadata. Re-check
the docs before submitting: field names and limits change.

Manual connection (custom MCP server in ChatGPT developer mode, or MCP Inspector)
keeps working and is the way to test before and after the listing.

## What OpenAI requires, and where it stands

| Requirement | Status |
| --- | --- |
| Remote MCP server on a stable public HTTPS URL | Fixed: `https://mcp.getmatics.com/mcp` (OAuth issuer `https://app.getmatics.com`); setup in docs/deploy-vps.md, not deployed yet |
| OAuth 2.1 with PKCE S256, protected-resource + authorization-server metadata, `iss` in responses | Done (since M5) |
| Client registration: CIMD preferred (ChatGPT's client id `https://chatgpt.com/oauth/client.json`), DCR as fallback | Done; CIMD in the package |
| Redirect URI `https://chatgpt.com/connector_platform_oauth_redirect` (or the callback-id one shown in the dashboard) | Accepted automatically from ChatGPT's client metadata document |
| Every tool has explicit `readOnlyHint`, `destructiveHint`, `openWorldHint`; clear names and descriptions; `securitySchemes` | Done (all 9 tools read-only, closed world) |
| Domain verification: token as plain text at `https://<mcp host or parent>/.well-known/openai-apps-challenge` | Done: set `OPENAI_APPS_CHALLENGE` on the app and mcp services |
| Website, support, privacy policy and terms URLs (HTTPS) | `https://getmatics.com/`, `/support/`, `/privacy/`, `/terms/`; fill `frontend/src/lib/legal.ts` |
| Package ZIP: `plugin.json` + `mcp.json` + icons, listing limits (name 30, subtitle 30, description 4000, ...) | `chatgpt-plugin/`, built and checked by `build.py` |
| 5 positive + 3 negative review test cases, run with the test account first | In `chatgpt-plugin/plugin.json`, written for the sample account |
| Reviewer test account with sample data, no MFA / email codes / magic links | `python -m getmatics.demo_data create --email ...` + WorkOS password login |
| Demo video URL showing the test cases | Recorded after deploy |
| Verified developer identity (individual or business) on the OpenAI Platform; submitter is org owner or has "Apps Management Write" | Person |
| No ads, no upsell or checkout links, suitable for 13+, minimal data | Met: free, read-only, business data only |

## Steps, in order

1. **Deploy** (P0-G) on one always-on server: [deploy-vps.md](deploy-vps.md).
   `getmatics.com` (public pages), `app.getmatics.com` (app, OAuth issuer),
   `mcp.getmatics.com` (MCP). The sync worker also keeps sample data fresh.
2. **Legal pages**: fill `frontend/src/lib/legal.ts` (operator name exactly as the
   verified OpenAI identity, support email, governing law, effective date). The
   "Draft" notice disappears when all four are set. They are drafts, not legal advice.
3. **Google OAuth app** (Google Cloud console): set the consent screen to *In
   production* with the domain, homepage, privacy policy link and the
   `https://www.googleapis.com/auth/adwords` scope, then submit for verification (scope
   justification + a short video of the Google connect flow). Until it is verified,
   only test users you add (max 100) can connect Google Ads, and they see an
   "unverified app" warning. Google Ads API access is tied to the Cloud project:
   Explorer access allows 2,880 operations a day; apply for Basic access before many
   users join.
4. **WorkOS**: production environment with the production redirect URI; enable email +
   password sign-in so the reviewer can log in without email codes. Create the
   reviewer user with a password, sign in once, then:
   ```bash
   docker compose exec app python -m getmatics.demo_data create --email reviewer@yourdomain
   ```
   (on the server: `docker compose -f deploy/prod/compose.yml exec app ...`). The user gets "Northwind
   Outdoor (sample)": a made-up Google Ads account with 6 months of data, a ROAS target
   of 4.0 and a monthly budget, which the sync job extends every day.
5. **Test** in ChatGPT developer mode against the production MCP URL with the reviewer
   login: run the 5 positive and 3 negative prompts from `chatgpt-plugin/plugin.json`
   and record the demo video (connect flow + the test cases).
6. **Build the package**:
   ```bash
   python chatgpt-plugin/build.py --developer-name "Verified Name" \
     --category "<category from the dashboard>" --demo-video-url https://...
   ```
   The getmatics.com addresses are the defaults. It refuses to write the ZIP if a submission limit is broken.
7. **Submit** at the OpenAI Platform dashboard (plugins): pick the organization and the
   verified developer identity, upload the ZIP, copy the challenge token into
   `OPENAI_APPS_CHALLENGE` and redeploy, wait for the automated tool scan, enter the
   reviewer email and password under "Review details", accept the attestations and
   submit. Feedback arrives by email; after approval you choose when to publish.

## After publishing

- MCP server changes (new tools, descriptions) are rescanned daily and go live after
  the automated checks. Metadata, icons or test-case changes need a new ZIP.
- Changing the MCP URL later needs OpenAI support: pick the final domain first.
- Keep the reviewer account and its sample data working for later reviews.
