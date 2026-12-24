# Spec: Platform Base upgrade plan (ab2-upgrade-plan)

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** planning only
- **Risk tier:** T0 (docs)   **Date:** 2026-12-23

## Outcome

One plan lists the later code, feature, and style upgrades, with tier, files, dependencies, and acceptance criteria. Wave 1 can land without touching the brokerage freeze.

## Why now

The Dec 23 audit mixed work that can start on main with work that collides with Claude Code's brokerage prototype. This doc applies the verified corrections and leaves product decisions to Danny.

## Corrections applied

- C1 is done on `ab1-brokerage-prototype` commit `5e72f70`, now pushed. PR #5 tip is `db3932c`. Do not redo C1.
- C8 is done on that same prototype tip. `docs/migrations-reserved.md` there lists `0039` as `brk_brokerage` in review and `0040` as next free. On main, `0039` is still listed as next free until PR #5 merges.
- Explore tiles and `starter-data --workspace` ship with PR #5. Do not open a separate PR for `ab1-explore-apps`.
- C6 stays in the plan only as a convention follow-up. Land already has `tests/test_land_view.py`. Other apps do keep tests under `platform_app/apps/<name>/tests/`, so a later colocated package is optional, not a missing test suite.
- S5 is 107 occurrences of `margin-top: 28px` across 47 files. It stays out of wave 1.

## Wave table

| Wave | Work | Depends on | Start when |
|---|---|---|---|
| 1 | S1 copper focus ring, S2 and S3 nav accessibility, S4 home hero spacing | `origin/main` only | Now |
| 1B | This plan | none | Now |
| 2 | C2 to C5, F1 to F3, S6, S7, S9, brokerage follow-ups | PR #5 merged and Danny lifts the freeze | Wait |
| 3 | F4 to F7 live data plans, F8 projects | freeze lifted for brokerage-unrelated apps; live fetch stays off | Plan now, build later |
| 4 | F9, F10, S8, ENABLED_APPS, deploy, auth | Danny decision | Wait |

## Code items

### C2. Seed-market and clear-samples commands

- Tier: T1 if the commands only write brokerage sample rows behind the existing seed path. T3 if they change deploy or live data flags.
- Files: `platform_app/apps/brokerage/views/cli.py`, seed helpers, docs that name the commands.
- Depends on: freeze lifted.
- Acceptance: either `flask` exposes the documented seed-market and clear-samples commands and a test runs them on SQLite, or the docs stop naming commands that do not exist.

### C3. Idempotent brokerage seed

- Tier: T1 for an app seed with no schema change.
- Files: `platform_app/apps/brokerage/__init__.py` (`seed()` is docstring only) and brokerage seed tests. There is no `seed.py` on the prototype.
- Depends on: freeze lifted.
- Acceptance: calling the brokerage seed twice leaves one copy of each sample row. A test seeds twice and counts rows.

### C4. Document the brokerage workspace

- Tier: T0.
- Files: brokerage README or `docs/specs/` note. No code unless a later branch needs it.
- Depends on: freeze lifted, so the note matches the merged prototype.
- Acceptance: the doc says brokerage uses the fixed `brokerage` workspace slug, and a reader can tell that apart from `current_workspace_id()`.

### C5. site_root and ENABLED_APPS regression tests

- Tier: T3. `ENABLED_APPS` and the `/` or `/homebase` entry points are deploy and app-enable settings. Danny decides.
- Files: tests for `/`, `/homebase`, and `ENABLED_APPS`. No production setting change in the test branch.
- Depends on: PR #5 merged.
- Acceptance: with the prototype on main, tests pin the current `/` and `/homebase` responses and the enabled-app set. They do not turn brokerage into the site root.

### C6. Colocated land tests

- Tier: T0.
- Files: optional `platform_app/apps/land/tests/`. Existing coverage is `tests/test_land_view.py`.
- Depends on: none, but not wave 1.
- Acceptance: if added, the new package follows the other apps and does not replace or weaken `tests/test_land_view.py`. If the team keeps land tests in `tests/`, this item is closed with no code.

### C7. Split oversized modules

- Tier: T1 when behavior does not change. One module per branch.
- Files: candidates include `platform_app/apps/worlddata/views.py` and other modules over about 500 lines. Brokerage modules wait for the freeze.
- Depends on: PR #5 merged. No behavior change.
- Acceptance: the split branch moves code only. Existing tests pass with the same expected values.

## Feature items

### F1. Point Messages at the deal-room inbox

- Tier: T1.
- Files: brokerage messages view and templates. Frozen now.
- Depends on: freeze lifted.
- Acceptance: the Messages tab opens the existing deal-room inbox. A page test follows the tab and sees the inbox, not the stub.

### F2. Direct member texts on brk_threads

- Tier: T1 for in-app messages. T3 if any send leaves the app.
- Files: brokerage messages slice and `brk_threads` queries.
- Depends on: freeze lifted. Outbound sends stay off.
- Acceptance: two members who know each other can open one thread and see a posted message. A test uses the local database only.

### F3. Market page from seed data

- Tier: T1.
- Files: brokerage market view, market templates, seed data. Frozen now.
- Depends on: freeze lifted. C2 if the page depends on a seed command.
- Acceptance: `/brokerage/market` lists seeded market rows. A test renders the page from local seed data.

### F4. Commodities real series

- Tier: T3. Live fetch and connector network flags. Danny decides when live fetch turns on.
- Files: commodities connectors, schedules, fixtures under `tests/fixtures/`.
- Depends on: plan only until Danny turns live fetch on. `CONNECTOR_ALLOW_NETWORK` stays false by default.
- Acceptance: fixture tests cover the new series. No test calls a live API. The UI keeps recorded or example badges when the row is not live.

### F5. World Data live macro refresh

- Tier: T3. Live fetch. Danny decides.
- Files: worlddata refresh hooks, connector fixtures.
- Depends on: same network default as F4. Browser live fetch stays off unless `WORLDDATA_BROWSER_LIVE_FETCH=1`.
- Acceptance: refresh tests read fixtures. A missing network flag leaves the app on recorded data.

### F6. Real Estate listing ingestion

- Tier: T3 if it fetches listings or sends alerts outside the app. T2 only for a local CSV or sheet import with no network.
- Files: realestate import path, fixtures.
- Depends on: Danny's choice of source. No live fetch in tests.
- Acceptance: an import test loads a local fixture and stores workspace-scoped rows. A network flag left off performs no outbound request.

### F7. Portfolio live pricing

- Tier: T3. Tiingo live quotes and quota handling. Danny decides.
- Files: portfolio pricing, Tiingo connector, fixtures.
- Depends on: `CONNECTOR_ALLOW_NETWORK` and the Tiingo key flag stay off by default.
- Acceptance: pricing tests use fixtures. Quota and missing-key cases stay covered. No test calls Tiingo.

### F8. Projects milestones and dependencies

- Tier: T2. Projects currently has only `pb_projects` and `pb_tasks`, so milestones or dependencies need a schema choice and likely a migration.
- Files: projects app models, views, templates, and a migration if new tables are needed.
- Depends on: none of the brokerage freeze. Not wave 1.
- Acceptance: a project can store a milestone and a dependency. A test creates both and shows them on the project page.

### F9. SMS one-time codes for brokerage phones

- Tier: T3. Auth and outbound SMS. Danny decides.
- Files: brokerage auth path, SMS flag, tests that the flag off sends nothing.
- Depends on: freeze lifted, and Danny's auth checklist plus rollback plan.
- Acceptance: with the SMS flag unset, a test proves no message is sent. Phone sign-in stays invite or owner controlled. No open signup.

### F10. NDA gate, RFQs, saved searches, e-sign

- Tier: T3 where the step is a legal gate, an outbound send, or a signature. T2 only for local saved-search records with no send.
- Files: brokerage views and templates after the freeze.
- Depends on: F1 to F3 and Danny's product order.
- Acceptance: each piece gets its own spec. A saved search stays inside the workspace. NDA, RFQ send, and e-sign do not ship without Danny's T3 approval.

## Style items

### S5. Replace repeated margin-top 28px

- Tier: T1, but large. 107 occurrences across 47 files.
- Files: the templates and generators that hard-code that margin.
- Depends on: wave 1 done. Split into small branches.
- Acceptance: those templates use one spacing class. A search finds no remaining inline `margin-top: 28px` in the touched files. Existing page tests still pass.

### S6. Brokerage header tap targets

- Tier: T1.
- Files: brokerage CSS header controls.
- Depends on: freeze lifted.
- Acceptance: header controls are at least 44px tall at 390px. A CSS test pins the rule.

### S7. Brokerage focus-visible styles

- Tier: T1.
- Files: brokerage CSS.
- Depends on: freeze lifted. S8 may change the accent first.
- Acceptance: keyboard focus on brokerage controls has a visible outline. A CSS test pins the selector.

### S8. Teal or copper for brokerage

- Tier: T1 for the CSS once Danny chooses. The choice itself is Danny's.
- Files: brokerage layout, `brk.css`, and the brokerage manifest accent if one exists.
- Depends on: freeze lifted and Danny's decision.
- Acceptance: the chosen palette is the only brokerage accent, and a CSS test pins that accent.

Option A, keep teal. A phone user opening `/homebase` sees a dark teal header, a green-teal action color, and a bottom tab bar. The page is one column, at most about 640px wide. Dark mode can invert the teal surfaces. Moving from the copper Hello DB home to brokerage feels like entering a separate product. That split is useful if brokerage should feel private and phone-first. It is costly if people expect one site.

Option B, move brokerage toward copper. The same phone layout stays, but the header and buttons use `#9a4a24`, the warm cream surfaces, and the copper focus border. Crossing from `/home` to brokerage keeps one accent. The bottom tabs and single column can stay. The prototype's teal identity and dark-mode teal surfaces would be redesigned. Danny decides. This plan does not change either palette.

### S9. Market and chat CSS files

- Tier: T1.
- Files: new `brk-market.css` and `brk-chat.css`. Neither file exists on the prototype. Deal-room chat styles currently live in `brk.css`. Frozen now.
- Depends on: freeze lifted, and F2 or F3 if those pages are still stubs.
- Acceptance: Market and chat styles live in their own files and load only on those pages. A template test checks the stylesheet link.

## Verified details (Dec 23, 2026, about 7:30 PM PT)

Sources: `origin/main` `818fee2`, `origin/ab1-brokerage-prototype` `db3932c`, and live fetches of platform.sourflour.org. No live connector was called.

### Live site

- `/` and `/home` return 200. The home hero is followed immediately by `home-grid`. Wave 1 spacing is not on main yet.
- `/brokerage/` redirects to `/login`. The live brokerage app is still the empty shell.
- `/homebase` returns 404. `/land/` returns 404.
- The signed-out home cards are commodities, portfolio, realestate, opportunities, meals, projects, worlddata, brokerage, watchlists, alerts, and inbox. Demo and land are absent from that page.

### PR #5 tip `db3932c`

Commits after `774217c`: `ceaedc4` Explore tiles, `8557dfc` `starter-data --workspace`, `5e72f70` migration head tests to `0039_brk_brokerage`, and merge `db3932c`. CI on this tip was still running when these notes were written.

### Brokerage gaps on that tip

- Messages tab links to `brokerage.messages`, which renders `brokerage/_todo.html` with "This page is being built." Deal rooms already work at `/brokerage/inbox` and `/brokerage/rooms/<id>`. The tab marks itself current for inbox and room endpoints, but the tab href still opens the stub.
- `brk-live.js` is one comment line. It is loaded with `data-unread-url` pointing at `/brokerage/unread`, which already returns JSON.
- `/brokerage/market` is the same stub. No template links to it. `brk_market_refs` exists. `seed_data.py` holds 27 indicators and 46 sample listings. Indicator `as_of` dates run from 2025-12-17 to 2026-12-24. Nothing loads those rows yet.
- `flask brokerage` implements only `make-manager` and `sample-deals --yes`. `seed-market` and `clear-samples` are named in `models/market.py`, `models/member.py`, and `seed_data.py`, and are not commands.
- `seed()` in `apps/brokerage/__init__.py` has a docstring and no body. `flask seed` therefore adds no brokerage rows.
- Brokerage data uses workspace slug `brokerage` through `access.workspace()`, not the request workspace.
- `site_root=True` on the brokerage manifest. `/` opens brokerage only when no other enabled app already owns `/`. Demo still owns `/` when demo is enabled. `/homebase` always serves the core landing on the prototype.
- Phone sign-in is phone plus PIN. Five wrong PINs pause the account for 15 minutes. Ten lock it until a manager unlocks it. The prototype does not send SMS. Share and reset flows build an `sms:` link for the user's own phone.
- Style: `--brand #0f3d3e`, `--accent #1f8a70`, `--tap 48px`, content max width 640px. Header brand is 40px tall. `.brk-me` is 36px tall. Form focus is `:focus` with `outline: 3px solid rgba(31,138,112,.35)`. There is no `:focus-visible` rule.
- Large files: `views/rooms.py` 499 lines, `views/contacts.py` 401, `tests/test_manager.py` 771, `tests/test_rooms.py` 757, `tests/test_auth.py` 681.

### Main app facts

- Commodities catalog has 22 example rows, all `pinksheet`. Eight bakery or related inputs are placeholder proxies: flour to wheat, butter to palm oil, milk to soybean oil, eggs to soybeans, diesel to fixture-only `DIESEL_US`, lumber to iron ore, yeast to maize, salt to potassium chloride. The production starter watchlist has 18 real series and leaves flour, butter, milk, eggs, diesel, electricity, yeast, and salt out. Catalog schedules are created paused. Live fetch needs `CONNECTOR_ALLOW_NETWORK`, default false.
- World Data registers 12 FRED macro definitions and the derived spread `DGS10_MINUS_DGS2`, with no observations until refresh. Browser fetch needs both `WORLDDATA_BROWSER_LIVE_FETCH` and `CONNECTOR_ALLOW_NETWORK`.
- Real Estate listings enter by form, tracker CSV, or listings CSV. Sheet import caps are 256 KiB and 500 rows. Listing URLs are stored and never fetched.
- Portfolio Tiingo free-tier guards are 1000 requests a day, 50 an hour, and 500 symbols a month. Fixtures live in `tests/fixtures/tiingo/`.
- Projects has `pb_projects` and `pb_tasks` only. The README next step is still "Milestones, dependencies, materials lists." A milestone or dependency needs a new table or a new field, so F8 is T2 once that model is chosen.
- Land tests: `tests/test_land_view.py` has 35 tests. `platform_app/apps/land/tests/` does not exist. Land route prefix is `/land`.
- S5 recount on main: 107 occurrences of `margin-top: 28px` or `margin-top:28px` across 47 files. 102 are in 45 HTML templates. The other 5 are in `core/generator.py` (4) and `core/app_generator.py` (1).
- Main modules over 400 lines: `core/generator.py` 1010, `worlddata/views.py` 589, `core/cli.py` 534, `core/alerts/views.py` 421.
- Shared CSS still uses green only for `--ok` / `--sage` and the success flash. The form focus ring on main is still `rgba(29, 78, 69, .18)` until S1 merges. The stylesheet query is still `?v=copper-header`.

### What can start next

Wave 1 pull requests are open and waiting on CI. Brokerage implementation stays frozen until PR #5 merges and Danny lifts the freeze. F8 can be specified after Danny chooses the milestone and dependency model. Live fetch stays off.

## Out of scope for this branch

No application code, no brokerage edits, no migrations, and no screenshots in git.

## Acceptance criteria

1. This file lists C2 to C7, F1 to F10, and S5 to S9 with tier, files, dependencies, and acceptance criteria.
2. F9 and every item that touches auth, outbound sends, live fetch, `ENABLED_APPS`, or deploy settings is marked T3.
3. S8 describes the teal and copper options in words and leaves the decision to Danny.
4. Wave 1 items S1 to S4 are listed as the only code work that starts before the freeze lifts.
