# Spec: Platform Base upgrade plan (ab2-upgrade-plan)

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** planning only
- **Risk tier:** T0 (docs)   **Date:** 2026-12-23

## Outcome

One plan lists the later code, feature, and style upgrades, with tier, files, dependencies, and acceptance criteria. Wave 1 can land without touching the brokerage freeze.

## Why now

The Dec 23 audit mixed work that can start on main with work that collides with Claude Code's brokerage prototype. This doc applies the verified corrections and leaves product decisions to Danny.

## Corrections applied

- C1 is done on Claude's local `ab1-brokerage-prototype` commit `5e72f70`. Do not redo it. PR #5 CI on `774217c` may still fail those head tests until that commit is pushed.
- C8 (`docs/migrations-reserved.md`) belongs to Claude with the `0039` merge. On main, `0039` is still listed as next free.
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
- Files: `platform_app/apps/brokerage/seed.py` and brokerage seed tests.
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

- Tier: T1 for in-app records. T2 if a migration is required.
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
- Files: `brk-market.css`, `brk-chat.css`. Frozen now.
- Depends on: freeze lifted, and F2 or F3 if those pages are still stubs.
- Acceptance: Market and chat styles live in their own files and load only on those pages. A template test checks the stylesheet link.

## Out of scope for this branch

No application code, no brokerage edits, no migrations, and no screenshots in git.

## Acceptance criteria

1. This file lists C2 to C7, F1 to F10, and S5 to S9 with tier, files, dependencies, and acceptance criteria.
2. F9 and every item that touches auth, outbound sends, live fetch, `ENABLED_APPS`, or deploy settings is marked T3.
3. S8 describes the teal and copper options in words and leaves the decision to Danny.
4. Wave 1 items S1 to S4 are listed as the only code work that starts before the freeze lifts.
