# Portal design system

The portal is plain CSS with tokens (`frontend/src/app/globals.css`), a few shared
components (`frontend/src/components/`) and a module registry (`frontend/src/lib/modules.ts`).
No UI framework. Pages stay calm: one idea per card, colour only for problems and
the brand accent.

## Tokens

| Group | Tokens | Use |
| --- | --- | --- |
| Surface | `--page`, `--card`, `--soft`, `--side`, `--brand` | Page background, cards, quiet fills, sidebar, landing hero |
| Text | `--ink`, `--ink-2`, `--muted` | Headings and figures, body, secondary text |
| Lines | `--line`, `--line-strong` | Card borders, table rules |
| Meaning | `--accent`, `--info`, `--up`, `--down`, `--warn`, `--warn-ink`, `--live` | Actions, neutral info, better, worse, needs care, live dot |
| Shape | `--radius` (12), `--radius-sm` (8), `--radius-xs` (6) | Cards, inputs and chips, small marks |
| Space | `--space-1` … `--space-8` (4, 8, 12, 16, 24, 32, 40, 48 px) | All padding and gaps |
| Type | `--text-xs` … `--text-2xl` (12, 13, 14, 16, 20, 26 px), Inter | Labels to page titles |
| Layout | `--sidebar-w` (248), `--sidebar-w-collapsed` (68) | Sidebar widths |

New styles use these tokens rather than raw values.

## Module registry

`MODULES` lists every workspace section once: URL id, label, nav group
(Analyse, Connect, Manage), the capability needed to see it, and the data source it reads.

- The sidebar, the mobile menu and page titles read from the registry.
- A module whose capability the user lacks is hidden.
- URL ids never change (`dashboard`, `campaigns`, `data`), so old links keep working.
- `SOURCES` lists data sources. Planned ones (TikTok Ads, WooCommerce, CRM,
  accounting) appear only in the health list on Integrations, labelled **Planned**, with no button.
  Never imply that a planned integration works.

## Shared states (`components/states.tsx`)

Every module shows these the same way, with the same words:

| State | Component | When |
| --- | --- | --- |
| Loading | `LoadingState` (`page`, `kpis`, `table`, `list`, `card`) | First load; skeleton shaped like the content, `aria-busy` |
| Empty | `EmptyState` | Data loaded, nothing for this period or filter |
| Partial | `PartialState` | Some data missing (history importing, source not connected) |
| Stale | `StaleState` | Connected, nothing importing, newest import older than 30 h |
| Error | `ErrorState` | Request failed; offers **Try again** |
| Reconnect | `ReconnectState` | The platform refused our access |
| Needs connection | `NeedsConnectionState` | The module's source is not connected |

Rules:

- Missing data is never drawn as zero. Say what is missing and why.
- When a refresh fails but older numbers are on screen, keep them and say they are the last ones loaded.
- Actions in a state (Connect, Reconnect) show only to people who can take them; others are told whom to ask.

## Navigation and layout

- Sidebar groups: Analyse, Connect, Manage. Advertising and Settings list their pages under them. It collapses to icons (toggle at the top,
  remembered per browser) and starts collapsed below 1180 px. Under 900 px it becomes a menu sheet.
- A "Skip to content" link is the first focusable element; `<main id="main">` receives focus.
- A page header is one line: title, one status link to Integrations, then the filters. No
  breadcrumbs and no line that repeats the title. Subtitles only where a page needs explaining.
- On a phone, filters sit two per row and their popovers open full width.
- Page headers are sticky. Long tables use `.table-wrap.scroll` (sticky header, own scroll area).

## Keeping it calm (Dec 2026 refresh)

- Say a figure once per page. If the profit panel shows profit, the summary leaves it out.
- Key figures are one `.stat-grid` strip of `StatCard`s with hairlines, not separate boxes: label,
  figure with an optional small sparkline, change. No icons in figures.
- No gradients, glows, coloured card edges or icon tiles as decoration. An icon marks an action,
  a platform or a state.
- Amber and red are for something to fix, never for a healthy figure on a slow week.
- A wide table takes the full row and keeps its first column in view on small screens. On a phone,
  drop columns before cutting them off.
- History and evidence (past fixes, details) sit behind one line that says what is inside.

## Data colours and charts (Overview and Advertising redesign, Dec 2026)

- Tokens in `globals.css`: `--c-brand #142D26`, `--c-growth #10B981`, `--c-traffic #3979E8`,
  `--c-conv #8B5CF6`, `--c-attention #F5B942`, `--c-spend #F07845`, `--c-decline #E05265`,
  `--c-revenue #16B8C4`. Revenue teal is reserved for verified sales (Shopify); Google
  conversion value uses growth green.
- Metric colours are fixed (`lib/palette.ts` `METRIC_COLOR`): spend orange, conversions
  purple, clicks blue, conversion value green.
- Entities (campaigns, devices, match types) use `--s1..--s6` in a fixed order, validated
  for colour-blind separation in light and dark (attention amber is darkened to `#D99A1E`
  for marks). Colour follows the entity, never its rank; a 7th+ entity folds into "Other".
- Never two y-axes: spend and conversions are two stacked plots on one time axis.
- Every chart sits in `ChartCard` (`components/viz.tsx`): hover tooltip with exact values,
  dates and % of total or % change; legend toggles; PNG / PDF / CSV export; full screen;
  click-through where a detail view exists. Missing buckets are gaps, never zero.
- `LineChart` takes `openEnd` when the last day is still running: it is drawn dashed and the
  tooltip says "so far today", so half a day does not look like a drop.
- Bars under table names use `barWidth(share)`, so every row is measured against the same length.

## Fix this week (`workspace/FixThisWeek.tsx`)

- One self-contained card: it loads its own data (`GET /api/workspaces/{id}/fixes`) and always
  covers the last 28 complete days, so it can sit anywhere on a page.
- Three actions at most, ranked by money at stake. Amounts say what they are ("spent, no
  conversions" or "estimate"); never call them savings. No amount: "Room to grow", last.
- Results say what changed since the fix, not that the fix caused it. Days that aren't
  imported keep the state at "Checking".
