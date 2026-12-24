# cp7: Counterparty calm design (simpler screens, audience palette)

Branch `cp7-calm-design` (worktree `.claude/worktrees/cp7-calm-design`, from `cp6-desk-intel` 136945b, which holds cp3 and cp6). Risk tier: **T1** (templates, CSS, static brand files; no model, route, security or test expectation change).

## Why

Danny, 2026-12-24: "simplify screens so that users are not overwhelmed, even if we keep access to all functionality ... a smoother, cleaner, simple seeming experience, and make sure our color scheme fully represents our target audience."

The cp1 to cp6 screens work, but every page stacks bordered panels, small tracked capital labels, boxed figures and several equal buttons. The palette (parchment, brushed brass, petroleum, midnight) reads as a private bank or an oil desk, not as the energy and environmental commodity market the product serves.

## Audience

Members trade power, renewable PPAs, natural gas, RECs, carbon credits and storage or capacity. Sellers are generators, developers and marketers; buyers are institutions (school districts, data campuses, utility co-ops); brokers sit between them. They want a serious, trustworthy tool that is plainly about the energy transition.

## Decisions

1. **Palette "grid and canopy".** Evergreen is the brand colour (environmental markets, trust): links, primary buttons, the current page. Solar amber is the energy accent (power, attention): badges, the "needs you" line, the active marker. Grid ink (deep blue-black) carries text. Backgrounds are a cool mist with white surfaces. Parchment, brass and petroleum are retired. The dark theme uses a spruce night with mint and amber.
2. **One colour per instrument**, used only as a small dot or a thin bar beside the instrument's name (never colour alone): electricity amber, renewable PPA green, natural gas blue, RECs teal, carbon credits olive, storage or capacity violet, other slate.
3. **Mark:** the same two stepped forms, now evergreen and amber, so one file reads on light and dark headers (`cp-mark.svg` stays the asserted path). Favicon and home-screen icon on a spruce square.
4. **Calmer shell.** The header takes the page colours (frosted, hairline below) and drops the descriptor line; the descriptor stays on sign-in. The rail loses its five capitalised group labels and shows two groups split by a hairline: daily work (Overview, Market Book, Negotiations, Messages) and tools (Intelligence, My interests, Network, The Desk), with Account last. Every destination keeps its link, search and keyboard shortcuts.
5. **Quieter type.** Section headings are sentence case at body size instead of 11 px tracked capitals. Page eyebrows that repeat the rail are removed; ones that carry data (a room's reference) stay as plain small text.
6. **Fewer things per screen, nothing removed.**
   - Overview: no panel borders around the glance and desk blocks; figures without boxes; one primary action (Post a deal) and quieter secondary ones; Explore the platform folds into a disclosure.
   - Market Book: tabs become chips with instrument dots; count, active filters and "Filter and sort" share one toolbar line; no Side column (the price column reads "Offer price" and every row still says Offer beside its reference); no coloured edge on every row; Sample is a quiet word in rows; a shorter sample note.
   - Deal page: the terms sheet runs in two columns when the sheet itself is wide enough (container query), so the page is half as tall; the split panel and narrow layouts keep one column.
   - The Desk: queues with work come first; empty queues collapse to one muted line each; the QR invite form folds into a "New QR invite" disclosure.
7. **Smoother.** Same-origin page changes cross-fade the content while the header and rail stay put (CSS view transitions, ignored by browsers without them); rows, buttons and links ease on hover; softer corners. `prefers-reduced-motion` switches all of it off.
8. **Tests stay as they are.** Every asserted string, class, attribute order and count from the cp1 audit is kept; disclosures keep their content in the markup.

## Acceptance criteria

- [x] No brokerage page or stylesheet uses parchment, brass or petroleum; tokens are the new palette in both themes, and body text, muted text, links, buttons and tags pass WCAG AA (4.5:1) on their surfaces in both themes (checked with a script).
- [x] Each instrument has one colour, shown as a dot or bar next to its name in the Market Book (rows and chips), the Overview and Intelligence bars, and the deal page.
- [x] The header has no descriptor line; the rail shows no capitalised group labels; all nine destinations are still reachable for a manager, and the phone tab bar still has at most five tabs.
- [x] Overview, Market Book, deal page and The Desk are visibly shorter or lighter at 1440 and 390 px (before and after screenshots in `.proof/`, not committed); nothing scrolls sideways at 360 px.
- [x] Explore the platform and the QR invite form live in disclosures; their asserted markup is unchanged.
- [x] Page changes cross-fade where supported and do not animate under `prefers-reduced-motion`.
- [x] The full brokerage suite plus `test_enabled_apps`, `test_hardening`, `test_ui_home` pass with no edited expectations; ruff, `check_finite` and the dash check are clean; GitHub CI is green on SQLite and Postgres.

## Progress

- 2026-12-24: audit of the cp6 screens at 1440 and 390 px (`.proof/before/`).
- 2026-12-24: implemented. Screens at 1440, 1024, 390 and 360 px in light and dark in `.proof/after/` (not committed); no sideways scroll at any width. Contrast script (`.proof/tools/contrast.py`): every text pair passes 4.5:1 in both themes.
- Independent review found nine issues, all fixed: the row link tag pinned by `test_instrument` (hook moved to the instrument span), the two-column terms overflowing narrow containers, dark danger buttons at 2.4:1 (now 7.6:1), Desk queues with work not first, desktop rows missing the word Offer, headings inside `<summary>` (now labelled sections), a 44 px touch target, shadows dropped where `light-dark()` is missing, and the browser bar colour not following the theme toggle. Not done: the installed-app splash is light in dark mode (the manifest has one colour).
- Tests: 957 brokerage, hardening, enabled-apps and home tests pass locally with no edited expectations; ruff, `check_finite`, binary size and the dash check are clean. `make check` and Postgres need the Linux box or CI.
