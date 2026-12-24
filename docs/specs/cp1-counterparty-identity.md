# cp1: Counterparty identity, design system, shell, sign-in and Market Book

Branch `cp1-counterparty-identity` (worktree `.claude/worktrees/cp1-counterparty`, from `origin/main` 9fda532). Owner: the Counterparty session. Risk tier: **T1** for the visual slice (templates, CSS, JS, presentation helpers, no model or security change). The brand-text commit that changes asserted outbound text is **T2 `test-change`** and is kept separate so it can be dropped.

This file is the resumable plan: decisions, progress, test results and what is left. Update it at every checkpoint.

## Goal

Turn the Anonymous Brokerage UI into **Counterparty** (provisional name): a private, institutional workspace for energy and environmental commodity brokerage. Same routes, models, security rules and tests; new identity, design system, shell, sign-in and Market Book.

## Decisions

1. **Brand is configuration, not a rename.** `brand.py` holds name, descriptor and tagline, overridable with `BROKERAGE_BRAND_NAME`, `BROKERAGE_BRAND_DESCRIPTOR`, `BROKERAGE_BRAND_TAGLINE`. Templates read the Jinja global `cp_brand`. Tables, endpoints, the `brokerage` package, the `brk_` prefix and the workspace slug stay as they are.
2. **Wordmark:** title-case "Counterparty" set in an editorial serif, paired with an abstract mark. Three treatments (serif title case, spaced uppercase sans, lowercase sans) were rendered in the header, sign-in and favicon contexts before choosing (see Progress).
3. **Mark:** two identical stepped forms, one rotated half a turn, interlock into a square with a thin gap: two independent parties forming one structure; the steps read as a depth ladder. Upper form in ink or parchment, lower form in brushed brass; monochrome works with `currentColor`. It is an `<img>` (never inline `<svg>` in the layout, because `test_manager` forbids `<svg` on dead invite pages).
4. **Self-hosted fonts.** Danny approved vendoring three SIL OFL 1.1 Latin subsets on 2026-12-24 (Source Serif 4, Inter, IBM Plex Mono; woff2 from Fontsource, about 129 KB, licenses in `static/fonts/`). They are preloaded and served from the site, so there are no third-party font requests; the system stacks remain as fallbacks.
5. **Themes:** dark workstation and light editorial, both designed. Default follows the system; a toggle stores `cp_theme` in a cookie (no personal data) and the server renders `data-theme` on `<html>`, so there is no flash and no head script. The body class stays exactly as tests pin it.
6. **Legacy tokens are aliased** (`--bg`, `--card`, `--ink`, `--muted`, `--line`, `--accent`, ...) to the new semantic tokens, so chat and market CSS keep working in both themes while they are restyled.
7. **Honest market semantics.** Every listing is a selling interest (no bid side yet), so the Market Book labels rows **Offer** and never invents bids or spreads. A listing is indicative unless its poster marks it firm with a time limit; after the limit it reads as indicative again. Notional shows only for volume units at a fixed price. MW prices follow the convention the sell form states (power and PPAs per MWh; storage, capacity and other products per MW-month). Agreeing to terms in a room records them; nothing executes, confirms or settles a trade.
8. **Vocabulary** (nav): Overview, Market Book, Intelligence, Negotiations, Messages, Network, My interests, The Desk (managers), Account. Transactions and Watchlists are not shown until they exist.
9. **Tests constrain markup heavily** (about 836 brokerage tests). Asserted strings, classes and counts from `.proof/audit/tests.md` are kept; the shell never contains the words that some pages must not contain (Details, Shape, Total value, Delivery point, posted, Sample as a whole pill, Post a deal, Manager for non-managers, `/share`, `data-app=` other than the brand link, `<svg`, `name="q"` before page content).

## Slices

| Slice | Content | State |
|---|---|---|
| cp1 | brand config, mark and favicon, tokens and primitives, shell and nav, sign-in, Market Book, Overview restyle | merged (PR #26), live 2026-12-24 |
| cp2 | instrument page, Market Book split view, brokerage error pages, self-hosted fonts | PR #27 |
| cp3 | structured negotiations (migration 0047): proposals and counterproposals with revision comparison, firm or indicative with expiry, accept records terms, withdraw; negotiation workspace (conversation, terms panel, history; negotiations list on wide screens); Negotiations list shows where terms stand; firm or indicative listings; sample negotiations in the demo seed | PR (this branch) |
| cp4 | privacy fixes D1, D2, D3, D6, D9, D12, D13 and the brand name in outbound texts (T2 test-change). Token-out-of-URL (server access logs) is still to do; app-log redaction is PR #18 | PR #31 |
| cp5 | bid side (buying interest) and matching suggestions for brokers; needs a design that keeps rooms one per listing and counterparty | planned |
| cp6 | The Desk with needs-attention queues (expiring firm terms, terms awaiting a response, agreed but not revealed, quiet inquiries); Overview names negotiations waiting on you; Market Intelligence page head and two-column layout with provenance tags; demo walkthrough (`docs/guides/counterparty-demo.md`) | PR (cp6-desk-intel) |
| cp7 | calm design: audience palette (evergreen, solar amber, one colour per instrument), lighter shell and rail, simpler Overview, Market Book, deal page and Desk, smoother page changes; spec `docs/specs/cp7-calm-design.md` | PR (cp7-calm-design) |

## Acceptance criteria (cp1)

- [x] Every brokerage page shows the Counterparty wordmark and mark; the tab title ends with the brand name; favicon and home-screen manifest use the new mark.
- [x] Changing `BROKERAGE_BRAND_NAME` changes the visible name everywhere in the brokerage UI.
- [x] Desktop (1024px and wider) shows a persistent rail with grouped navigation and the private-session status; phones show a bottom tab bar of at most five items; nothing scrolls sideways at 360px.
- [x] Dark and light themes both pass WCAG AA contrast for body text; focus is always visible; motion respects `prefers-reduced-motion`.
- [x] Sign-in keeps every field name, the generic error, CSRF and the byte-identical failure page, and states privacy accurately.
- [x] The Market Book shows one aligned row per listing on desktop (side, instrument, region, delivery, volume, unit price, notional, reference) and a compact record on phones, with tabular figures and no invented data.
- [x] The full brokerage test suite passes with no edited expectations (the separate `test-change` commit aside), plus ruff, `check_finite` and the dash check.

## Acceptance criteria (cp2)

- [x] A deal page leads with the instrument, an asking-price block, a commercial terms sheet and a next step, and says a listing is a stated interest, not a firm or executable quote (fictional for sample rows).
- [x] Other active listings of the same type and region appear for context only, without owner identity.
- [x] At 1360 px and wider a book row opens beside the book; rows stay links, Esc closes, any failure opens the full page.
- [x] 400, 403 and 404 inside the brokerage keep its shell; a 404 never confirms existence.
- [x] Fonts are self-hosted (no third-party requests) and licensed.

## Acceptance criteria (cp3)

- [x] Only the buyer and the seller put terms forward and accept them; brokers and managers read; strangers get 404; a proposal id from another room is 404.
- [x] Every proposal is kept; a new one supersedes open terms; each card shows changed fields against the previous revision (the first against the listing).
- [x] Firm terms need a time limit; expired or withdrawn terms cannot be accepted; agreed terms end new proposals.
- [x] Accepting records who and when, reveals nobody and says nothing executes, confirms or settles a trade.
- [x] Conditions refuse contact details before the reveal; the poll returns proposal cards and flags the change.
- [x] Migration 0047 is additive, upgrades and downgrades, and `flask db check` is clean; clear-samples removes sample proposals.

## Acceptance criteria (cp6)

- [x] The Desk is manager only and lists, from recorded terms and dates, firm terms expiring within 24 hours (soonest first), terms awaiting a response, agreed terms whose names are not shared, and inquiries with no activity for a day; at most 10 rows each with a count and a link to all rooms.
- [x] The Desk says its queues are prompts for judgment, not matches or trades; names follow what managers already see.
- [x] The Overview names negotiations waiting on the member's own response, only to the side that must answer, with listing refs only.
- [x] Market Intelligence labels listed asks and public sources and keeps every existing hook.

## Progress log

- 2026-12-24: audit done (reports in the git-excluded `.proof/audit/`: tests, security, data, routes, domain). Baseline screenshots in `.proof/baseline/` (not committed). Prime Agent and the explore-apps lane confirmed no overlap: this lane owns `layout.html` and `home.html`; keep `data-explore-app` tiles and the brand link.
- 2026-12-24: wordmark explorations rendered (serif title case, spaced uppercase, lowercase) in header, sign-in, phone and favicon contexts; serif title case chosen. Commit `28c4979`: brand.py, present.py, mark and favicon, brk.css design system, shell with rail, tab bar and search dialog, sign-in, Market Book, Overview; titles and copy read the brand.
- 2026-12-24: QA rounds r1 to r4 (`.proof/r*`, 1920, 1440, 1280, 1024, 390 and 360 px, light and dark): fixed the signed-out grid squeezing sign-in, the rail background, clipped book columns at 1024 (full table now from 1280 px, compact three-column record below), gas precision and MW unit on the deal page (`$45.00 per MWh` for a MW PPA, not "per MW"). No page scrolls sideways at any width.
- Independent review (two agents: privacy and security, accessibility and correctness), every finding checked against the code and fixed: sign-in identity copy now names who can see a member's name; book links keep only allow-listed filters (a crafted `?endpoint=` gave a 500); lockout copy names the hard lock; dark chat links, back arrow and focus moved off 2.2:1 colours; header no longer overflows at 720 to 1099 px; focus rings visible on the dark header and in the search list; plain light fallbacks for browsers without `light-dark()` (iOS 16); 44 px touch targets on touch screens; Ctrl+K only where the dialog exists and never while typing; Ref column no longer claims to sort; Messages marks the current tab on phones in deal rooms.
- Book rows lay out by their own width (container queries), so the Overview panel never clips columns.
- Tests: 885 pass (brokerage suite, `test_enabled_apps`, `test_hardening`, `test_ui_home`, 31 new in `tests/test_brand.py`), ruff clean, `check_finite` ok, no dashes in changed files. `make check`, STRICT and Postgres were not run (no make or Postgres on this Windows box); CI covers them once pushed.
- 2026-12-24: the Prime Agent owns the log redaction (PR #18) and merged the handoff PR #11 into main as `8e1f0b8`; this branch is based on `9fda532` and does not need it.
- New tests: `tests/test_brand.py` (31): brand defaults and overrides, theme cookie allow-list, role-aware rail with at most five phone tabs, unit price and unit, tenor, book rows without owner identity, no invented prices, sample note, instrument tabs keep filters.

- 2026-12-24: PR #26 (cp1) passed an independent review after two fixes (notional only where quantity times price is a value; MW price units stated on the sell form), passed CI on SQLite and Postgres, merged as `b8d1b93` and was live within minutes (sign-in shows Counterparty).
- 2026-12-24: cp2 (PR #27) and cp4 (PR #31) opened with independent reviews; cp3 built on both: 946 tests pass locally with the new `test_negotiations.py`, migration 0047 upgrades, checks and downgrades on SQLite.

## How to resume

1. Worktree `C:/Users/918825809/platform/.claude/worktrees/cp1-counterparty`, branch `cp1-counterparty-identity`.
2. Local server: `.proof/tools/devenv.sh` (copies of the scratchpad tools; paths inside point at the session scratchpad) (SQLite `cp-dev.db`, demo manager phone (415) 555-0142, test PIN in `mkmember.py`), `flask run --port 5077`. Screens: `python .proof/tools/shots.py <label> [widths] [light|dark] [pages]` writes `.proof/<label>/`.
3. Tests: `.proof/tools/runtests.sh <label>` runs the brokerage suite in four shards (about 4 minutes) and prints failures from the junit files.

## Status report (2026-12-24)

Live at platform.sourflour.org (follows main): cp1 (#26), cp2 (#27) and cp4 (#31). In review: cp3 (#32, migration 0047) and cp6 (#33).

| Mandate deliverable | State |
|---|---|
| Configurable provisional identity (name, descriptor, tagline from config or env) | done |
| Wordmark and mark, favicon, home-screen icon | done |
| App-scoped design system (tokens, dark and light, type, components) and self-hosted fonts | done |
| Sign-in redesign with accurate privacy and scope copy | done |
| Workstation shell (rail, search dialog, keyboard), phone bottom bar | done |
| Market Book (aligned rows, filters, tabs, split view), instrument page | done |
| Firm or indicative interest with time limits | done in #32 (offers only) |
| Structured negotiations with revisions, comparison, accept, withdraw, expiry | done in #32 |
| Negotiations list with where terms stand | done in #32 |
| The Desk queues for brokers and managers | done in #33 |
| Market Intelligence with provenance tags | done in #33 (restyle; no price history charts) |
| Privacy fixes from the audit (D1, D2, D3, D6 partial, D9, D12, D13) | done |
| Demo environment (sample negotiations) and walkthrough | done (#32, #33) |
| Before and after screenshots | produced locally (not in git, per the data rules) |
| Transactions as a separate workspace, exports | deferred: an agreed room is the transaction record today |
| Buying interest (bids) and matching suggestions | deferred: needs a design for rooms on bid listings |
| Watchlists, saved views | deferred |
| Moving join and PIN tokens out of the URL path | deferred (app logs are redacted by #18) |

## Next, in priority order

1. Bids (buying interest) in the book, then explainable match suggestions on The Desk for comparable instruments only.
2. Join and PIN-reset tokens out of the URL path (a fragment read by script, posted, then a token-free URL), so server access logs never hold them.
3. Transaction record page for agreed rooms: agreed terms, status history, documents, an exportable summary marked as a record, not a confirmation.
4. Instrument fields that brokers asked for: registry, vintage, certification, and settlement point, entered per instrument type.
5. Watchlists and saved book views; notification preferences.
6. Price history charts only from recorded observations with provenance (never generated).

## Danny's decisions (2026-12-24)

"let's get everything completed, merged, and put on Live"; "i approve the merge. I do not want to do any checks myself". This lane merges its own PRs after green CI and an independent review, then checks Live. Approved: self-hosted fonts, migration 0047 (0040 to 0046 are reserved for other lanes), brand name in outbound texts.

## Earlier open questions (answered above)

1. Vendor OFL fonts (IBM Plex Sans and Mono, Source Serif 4, about 200 KB of woff2) as an exception to the no-binaries rule?
2. Approve migration 0040 for bids, firmness, expiry and structured proposals (cp5)?
3. Outbound share and PIN texts say "Anonymous Brokerage"; switching them to the brand name changes asserted test text (T2 `test-change`).
