# Spec: Production UX and browser QA (prod-ux-qa)

- **Requested by:** Danny (Work Burst)   **Owner (builder):** Platform production UX and browser QA
- **App:** core plus all enabled apps (docs only)
- **Risk tier:** T0   **Date:** 2026-12-23

## Outcome (one sentence, observable)

A reviewer can read this spec and know, from rendered pages rather than source alone, what a new visitor sees on https://platform.sourflour.org/, what a signed-in local owner can do on `origin/main`, and which product defects to fix first.

## Why now

Production currently opens on Anonymous Brokerage PIN sign-in. The first QA pass recorded that front door, the Hello DB brand, and signed-in home-card copy. This revision updates the baseline to current `origin/main` and notes the home-card work already in review.

## Scope

- In: production public and redirecting routes at desktop (~1280px), tablet (~768px), and phone (~390px); local signed-in walk of `origin/main`; findings, readiness notes, recommended fixes.
- Out: merging, deploying, changing production, enabling live network fetch, editing Anonymous Brokerage auth or PIN flows, guessing production passwords, logging into production.

## Method

1. First fetched `origin/main` at `5a0973d44696fe3edbc287f9a990a351517237df` for the rendered production pass. Later refreshed the baseline to current `origin/main` `8e1f0b80343d8d29e10145fda75be5258769bb0e` (`Merge pull request #11 from dgabriner/ab3-counterparty-handoff`, 2026-12-23 21:55 PT).
2. Worked on branch `cursor/prod-ux-qa` in worktree `/workspace/worktrees/cursor/prod-ux-qa`. Did not edit `main`.
3. Probed production with HTTP (no login) and opened each route in headless Chrome at 1280x900, 768x1024, and 390x844. Screenshots are under `/opt/cursor/artifacts/` and are not in git. A later recheck on 2026-12-23 evening PT still showed `/` as brokerage PIN sign-in, `/version` with `sha: null`, and `/homebase` branded Hello, DB.
4. Measured horizontal overflow with Playwright (`scrollWidth` vs `clientWidth`) on sampled production routes. None of the sampled production pages overflowed sideways.
5. Started a local throwaway SQLite app from the worktree (`flask db upgrade`, `flask seed`, `CONNECTOR_ALLOW_NETWORK=false`). Signed in with the documented development owner from README and `.env.example`: `owner@hello-db.local`. Did not sign in on production.
6. Walked signed-in `/home`, nav, search, inbox, and each app home. Completed one primary workflow per app where seed data allowed. Counted clicks from `/home`. The signed-in walk used the earlier local tree; current `main` still has the same `"Sign in"` directory fallback in `home_cards.py`.
7. Production `GET /version` returned `{"app_env":"production","sha":null,"short":null}`. The live commit is not visible. Production `GET /health` reported `status: ok`, SQLite, and `series: 0`.
8. Local default `ENABLED_APPS` turns on 10 apps, including Demo and Land. Production `/homebase` says "8 apps enabled" and lists Commodities, Portfolio, Real Estate, Opportunities, Meals, Projects, World Data, and Anonymous Brokerage. Demo is off on production, so brokerage `site_root` owns `/`.

Inspection window: 2026-12-23 evening PT. Production recheck after the main refresh: about 23:23 PT.

## Production route table

| Route | HTTP | Lands on | Auth asked | New user can tell what Platform is? |
|---|---|---|---|---|
| `/` | 302 to `/brokerage/login` | Anonymous Brokerage PIN sign-in | Brokerage phone + PIN | No. The page never names Platform, Hello DB, or the other apps. |
| `/homebase` | 200 | Core welcome, 8 app cards | None | Partial. Cards describe apps, but the brand is "Hello DB", cards are not links while signed out, and `/` never sends people here. |
| `/home` | 200 | Public home dashboard | Platform email login for data | Partial. Copy says sign in to see portfolio, movers, news, and inbox. Every card title is "Sign in". |
| `/login` | 200 | Platform email + password | Platform email login | Weak. Title and brand are "Hello, DB" / "Hello DB". Invite-only copy is present. |
| `/brokerage/` | 302 to `/brokerage/login` | Brokerage PIN sign-in | Brokerage phone + PIN | Only as a brokerage. No Platform home link on this signed-out page. |
| `/commodities/` | 302 to `/login?next=/commodities/` | Platform email login | Platform email login | No. After redirect the form does not name Commodities. |
| `/portfolio/` | 302 to `/login?next=/portfolio/` | Platform email login | Platform email login | Same as commodities. |
| `/realestate/` | 302 to `/login?next=/realestate/` | Platform email login | Platform email login | Same as commodities. |
| `/opportunities/` | 302 to `/login?next=/opportunities/` | Platform email login | Platform email login | Same as commodities. |
| `/meals/` | 302 to `/login?next=/meals/` | Platform email login | Platform email login | Same as commodities. |
| `/projects/` | 302 to `/login?next=/projects/` | Platform email login | Platform email login | Same as commodities. |
| `/worlddata/` | 302 to `/login?next=/worlddata/` | Platform email login | Platform email login | Same as commodities. |
| `/search` | 302 to `/login?next=/search` | Platform email login | Platform email login | Same as commodities. |

Signed-out production nav on Platform pages is only Home, API docs, and Sign in. App names are hidden until login (`login_required=True` on app nav items).

## Is `/` opening as brokerage PIN confusing for Platform users?

Yes. A person who types `platform.sourflour.org` sees a teal Anonymous Brokerage header, "Use your mobile number and PIN", and invite/QR copy. There is no Platform name, no email login, and no link to `/home` or `/homebase`. Platform email users have no cue that `/login` exists. Brokerage members get a coherent phone-first sign-in. The confusion is for everyone else, including the owner opening the site root.

Evidence: `/opt/cursor/artifacts/prod/desktop-root.png`, `tablet-root.png`, `phone-root.png`. Rechecked after `origin/main` moved to `8e1f0b8`: `/` still serves the brokerage PIN page.

## Findings ranked by severity

### High

1. **Site root is a brokerage PIN wall.** `/` and `/brokerage/` both redirect to `/brokerage/login`. Platform identity is absent. `/homebase` exists and explains the apps, but nothing on the root page points there. This is still true on production after PRs #6 through #11 landed or closed.
2. **The product is still branded Hello, DB / Hello DB.** Page titles, header, and footer on production Platform pages say Hello DB. A new user cannot tell this site is Platform. Brokerage pages at least say Anonymous Brokerage.
3. **Signed-in home cards on current `main` still say Sign in for apps with no `home_summary`.** Local seed has four example opportunities, and `/dashboard` lists them, but the `/home` Opportunities card still says "Sign in". Brokerage does the same for a signed-in owner. Cause on `8e1f0b8`: `home_cards.py` uses a directory fallback whose metric is the string `"Sign in"` whenever an app has no package-level `home_summary(user)`. Opportunities defines `home_summary` in `summary.py` with a different signature. Brokerage defines none. Open PR #13 (`cursor/home-command-center-3721`) changes signed-in `/home` so those cards say "Open this app" instead of "Sign in", and it adds signed-out `/homebase` "Sign in to open" links. Treat that as in review. After #13 lands, this is no longer an unfixed `main` defect.
4. **Production data looks empty.** `/health` reports `series: 0` and `last_ingest: null`. Live fetch was left off. App homes on production redirect to login, so empty states inside apps were not viewed while signed in. A signed-in production owner would likely see empty or starter-only apps until data is loaded by an approved path.
5. **`GET /version` does not show the deployed SHA.** `sha` and `short` are null, so this QA pass cannot confirm which commit production is running.

### Medium

6. **Login lands on `/dashboard`, not `/home`.** After local owner sign-in the browser opens "Your account", repeats the home cards, and shows Generate API token. The useful app summary is split across two pages.
7. **Signed-out `/homebase` cards on current `main` and production are not links.** Nav items require login, so the welcome cards show titles and descriptions only. The only next step is "Open the home dashboard", which then asks the visitor to sign in again. PR #13 adds "Sign in to open" on those cards. That change is in review, not on `main` yet.
8. **App login redirects drop context.** Opening `/commodities/` (and the other apps, plus `/search`) shows the same email form with no "Sign in to open Commodities Tracker" line. PR #13 returns login to the named app from `/homebase`; the generic `/login?next=` page itself is unchanged in that PR.
9. **Signed-in nav is overcrowded.** Local owner nav wraps to three rows on desktop (Home through Admin). On a 390px phone the open menu shows Home through Brokerage; Search, Watchlists, Alerts, Inbox, Settings, Team, Admin, and Sign out sit below the fold. Production signed-in nav was not opened (no production login). Current `main` now marks the current nav link with `aria-current="page"`.
10. **App homes bury the primary list.** On phone, Commodities opens on Add commodity; the watchlist is below the fold. Portfolio is a long dashboard of forms, charts, and tables. Real Estate puts watch areas and two CSV importers above the shortlist. Projects puts Due soon / Quick add / Import above the project list. Meals on phone is usable as stacked day cards, but the week is a long scroll.
11. **Brand link does not go to `/home`.** `home_url()` uses the first enabled app. On production that is Commodities, which then redirects a signed-out visitor to email login. Locally the brand goes to Demo greetings.
12. **Two sign-in systems do not introduce each other.** Brokerage PIN pages never mention Platform email login. Platform `/login` never mentions brokerage PIN. A Platform owner who follows Brokerage in the signed-in nav gets "Members only" locally, which is clear, but the public root never offers that explanation.

### Low

13. Public `/home` card titles on current `main` and production are all "Sign in", so the app name is only a small kicker. The cards still describe each app. PR #13 makes the signed-out metric the app purpose and keeps a Sign in detail.
14. Production `/status` is plain and readable: service up, SQLite, jobs not in the web process.
15. Sampled production pages had no sideways overflow at 1280, 768, or 390. Text on login, home, and homebase was readable. Phone brokerage PIN fields and the Sign in button are large enough to tap.
16. Local `/land/` returns 404 because `LAND_WORKSPACE_ID` is unset. Land still appears on signed-in `/homebase` as a card with no nav link.
17. Current `main` already includes the copper focus ring, current-nav marking, and home hero spacing from the earlier open PRs. Those items are no longer waiting on #6 to #8.
18. Search for `oil` locally returned commodities, holdings, theses, claims, evidence, series, and news. Inbox showed one unread fake alert. Both worked.

## Local signed-in walk

Sign-in succeeded with the documented development owner. Live fetch stayed off.

| Surface | Result | Clicks from `/home` | Confusion |
|---|---|---|---|
| `/home` | Cards for most apps; Opportunities and Brokerage say Sign in on current `main` | 0 | High on current `main`: signed-in user is told to sign in. PR #13 changes that copy. |
| Nav | All enabled apps plus core tools | 1 | High on phone: account tools below the fold |
| Search `oil` | Grouped hits across apps | 2 (type + enter) | Low |
| Inbox | 1 unread fake equity alert; Open works | 1 to 2 | Low |
| Commodities | Seed watchlist and charts; detail for Example Butter (fake) | 2 | Medium: add form sits above the list |
| Portfolio | Example holdings and charts; holding detail `FAKE-C` exists | 2 | Medium: home is a long dashboard |
| Real Estate | 3 example properties; first table link is a watch area, not a listing | 2 to reach the area filter | Medium: shortlist is far down the page |
| Opportunities | Deadlines and type tables; detail for Example creek parcel lead (fake) | 2 | Low on the app home; High on the current `main` `/home` card |
| Meals | Week of Dec 21 with 5 planned meals; recipe Example Overnight Oats (fake) | 2 | Low to medium on phone length |
| Projects | 2 example projects, 1 overdue; first content link is the Due soon pill | 2 to filter, 3 to open a project | Medium |
| World Data | Four seed theses; BTC thesis detail with claims and charts | 2 | Low |
| Brokerage | Members only for the Platform owner; Set up Manager Mode shown, not used | 1 | Medium: expected for a non-member; PIN setup was not exercised |

Demo greetings own local `/` because Demo is enabled. That is not production behavior.

## Product-readiness notes per app

**Platform core.** Not ready as a public front door. Branding, root routing, signed-out discovery, and post-login landing all point at leftover Hello DB / brokerage defaults. `/home` and `/homebase` are the only pages that explain the product, and `/` hides both. PR #13 improves home and homebase copy; it leaves `/` on brokerage.

**Anonymous Brokerage.** Signed-out PIN page is visually clear for invited phone users at all three widths. It is the wrong first page for Platform users. Auth and PIN flows were documented only, not changed. Local owner is not a brokerage member.

**Commodities.** Local seed makes a usable watchlist, bakery basket link, charts, and detail pages. Production is behind email login and has zero series. Phone home starts with the create form.

**Portfolio.** Local seed shows value, allocation, scenarios, and holdings. The home page is dense. Production is behind login.

**Real Estate.** Local seed shows watch areas, deal calculator, and a shortlist. Map tiles stay off without `MAP_STYLE_URL`. Production is behind login.

**Opportunities.** Local app home is usable and detail pages are clear. The current `main` `/home` summary card is wrong for signed-in users. PR #13 is the in-review fix for that card.

**Meals.** Local week plan, shopping list, and recipe detail work. Phone layout stacks meals by day. Production is behind login.

**Projects.** Local task inbox, overdue count, and project detail work. The home page is a long stack of forms and lists. Production is behind login.

**World Data.** Local macro board, thesis detail, and search hints work on fixture seed. Production is behind login. Live browser fetch was not enabled.

**Land.** Off on production's 8-app list. Local `/land/` is 404 without snapshot config.

**Demo.** Enabled locally, owns `/`. Not on the production 8-app welcome list.

## Recommended fixes

Docs-only in this PR. Do not reopen the landed or closed work from PRs #6 through #11.

1. Make `/` a Platform chooser or send signed-out Platform visitors to `/homebase` or `/login`, and keep brokerage PIN at `/brokerage/`. This is a product decision (T2/T3 if auth routing changes). Do not change PIN hashing, lockout, or invite rules in the same patch.
2. Rename visible brand, titles, and footer from Hello DB to Platform, or to the name Danny wants on the live site.
3. Point the brand link at `/home` (or `/homebase` when signed out).
4. Review and land PR #13 for signed-in home cards and signed-out `/homebase` "Sign in to open" links. After that lands, do not treat the current `"Sign in"` directory fallback as an unfixed `main` defect. A later patch can still add real `home_summary(user)` hooks for Opportunities and Brokerage so those cards show counts, not only "Open this app."
5. After login, send people to `/home` unless `next` is set. Keep `/dashboard` as the account page.
6. On `/login?next=...`, name the destination app.
7. After PR #13, signed-out `/homebase` cards should already offer Sign in to open. Recheck that in a browser after it lands.
8. Collapse signed-in nav: one Apps menu, keep Search / Inbox visible, park Admin and API docs.
9. On app homes, put the primary list first and the create form second, especially at 390px.
10. Set `APP_GIT_SHA` or `VERSION_FILE` on production so `/version` reports the live commit.
11. Treat empty production series as a data-readiness item. Do not turn on `CONNECTOR_ALLOW_NETWORK` without Danny (T3).

## PR status noted (not merged by this branch)

Landed or closed:
- #6 copper form focus ring (closed; landed with the ab2 integration on `main`)
- #7 current nav link and phone menu state (closed; landed with the ab2 integration on `main`)
- #8 home hero to card spacing (closed; landed with the ab2 integration on `main`)
- #9 Platform Base upgrade plan (closed)
- #10 brokerage texting, market, seed, security fixes (merged)
- #11 Anonymous Brokerage to Counterparty handoff (merged)

Open:
- #12 commodities lineage, suppliers, and procurement desk
- #13 home command center: signed-in `/home` no longer says Sign in on Opportunities and Brokerage; signed-out `/homebase` gets Sign in to open
- #14 Work Burst migration numbers and merge order
- #15 platform design system spec
- #16 Projects Today command center
- #17 this docs-only QA spec

## Evidence

- Current `origin/main`: `8e1f0b80343d8d29e10145fda75be5258769bb0e`
- First QA baseline: `5a0973d44696fe3edbc287f9a990a351517237df`
- Production `/version`: sha null (rechecked after the main refresh)
- Production `/`: brokerage PIN sign-in (rechecked)
- Production `/homebase`: Hello, DB, 8 apps enabled (rechecked)
- Production `/health`: ok, sqlite, series 0
- Local sign-in: documented development owner, success, landed on `/dashboard`
- Production screenshots: `/opt/cursor/artifacts/prod/{desktop,tablet,phone}-{root,homebase,home,login,brokerage,brokerage-login,commodities,portfolio,realestate,opportunities,meals,projects,worlddata,search}.png`
- Local screenshots: `/opt/cursor/artifacts/local/`
- Overflow: sampled production routes `overflowX: false` at all three widths
- `make check` on this revision: ruff, finite-check, binary-size, hooks-test 113/113, pytest on SQLite (100%), pytest on Postgres (100%, `.env.postgres` present), `flask db upgrade` plus `flask db check` (no drift). gitleaks ran and reported 2 findings, both already on `origin/main` `8e1f0b8`: `generic-api-key` on `platform_app/apps/brokerage/tests/test_messages.py` lines 391 and 397 (`client_token` fixture strings). This docs change did not add those lines. Result: `make check` failed at the secrets gate. SQLite and Postgres suites passed.

## Acceptance criteria

1. The spec records method, ranked findings, per-app readiness, and recommended fixes.
2. Production SHA is reported as not visible when `/version` returns null.
3. Screenshots stay out of git.
4. No production login, deploy, merge, live fetch, or brokerage PIN edits.
5. Home-card and `/homebase` findings distinguish current `main` from open PR #13.

## Retro

- Rendered `/` is still a brokerage PIN page after `main` moved to `8e1f0b8`.
- Signed-in `/home` on current `main` can still say "Sign in" on cards even when seed data exists; PR #13 is the in-review fix.
- Docs-only stayed the right scope. The earlier collision note about PRs #6 to #10 is stale.
