# Spec: Opportunities discovery, qualification and execution engine

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** opportunities
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

A workspace member can record richer opportunities, score them with a transparent ranking, run an application lifecycle with reusable profiles and approved material, watch deadlines and saved views, and ingest fixture or manual sources, with live network and AI off by default and no automatic submission.

## Why now

The Opportunities app tracks grants, loans, business leads and land leads. Income, cost reduction, farm projects, bakery expansion, consulting and career moves need classification, qualification, application work and source provenance in the same workspace.

## Scope

- In: richer `opp_opportunities` columns, configurable categories, qualification scoring, application workbench, organization profiles, approved reusable material, deadline dashboard, saved views, source registry, fixture and manual ingest, optional research findings that need human review, additive migration `0043`, tests, README.
- Out (non-goals): live fetches unless `CONNECTOR_ALLOW_NETWORK` is true, submitting applications, sending email or SMS, paid AI calls, inventing probability of success, dropping or renaming existing columns, cross-app imports.

## Allowed paths

- `platform_app/apps/opportunities/**`
- `migrations/versions/0043_opp_engine.py`
- `docs/specs/opportunities-engine.md`
- `docs/migrations-reserved.md`
- `platform_app/apps/opportunities/README.md`
- `README.md` (app table row)
- `tests/test_migration_0024.py` (single-head assertion moves to 0043)
- `tests/test_migration_0038.py` (keeps the main single-head line check)
- `tests/test_migration_0040.py` (single-head assertion stays on 0043)
- `tests/test_migration_0041.py` (single-head assertion stays on 0043)
- `tests/test_migration_0043.py`

## Forbidden

- Cross-app imports, live API calls in tests, secrets, outbound sends, automatic application submit, changing expected values of existing tests.

## Data and sources (if any)

| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| CSV upload | member POST `/opportunities/import` | 256 KiB, 500 rows | User supplied. Fixture file is fake and marked meta.example. |
| Source URL column | stored text only | max 1000 characters, http or https | Never fetched from the opportunity row. |
| Source registry | RSS, API, official, manual | poll interval, daily fetch cap, `CONNECTOR_ALLOW_NETWORK` default false | Demo sources read offline fixtures. Real sources are not fetched while network is off. |
| Research findings | local structured extract, optional AI flag | `OPPORTUNITIES_AI_ENABLED` default false, max findings per run | Findings stay pending until a member reviews them. |

## Acceptance criteria (testable)

1. Given a signed-in viewer, when they open `/opportunities/`, then the existing 30-day deadline list and grant, loan, business and land groups still appear, plus dashboard sections for actionable rows, new discoveries, grant funding, loans, applications in progress, missing eligibility, follow-ups and saved views.
2. Given a member, when they save an opportunity with extra categories, organization, geography, amounts, cycle and deadline, then those fields round-trip on the detail page and API.
3. Given qualification inputs, when the ranking runs, then each criterion is scored or marked unknown, the total is a weighted average of known criteria, probability is used only when the user entered it, and missing facts become questions.
4. Given eligibility, when it is stored, then the value is one of confirmed, potentially_eligible, ineligible or unknown.
5. Given an opportunity, when a member moves it through discovered, screening, researching, qualified, preparing, submitted, awaiting decision, awarded, declined or closed, then the status is stored. Legacy statuses new, researching, applying, passed and won remain valid.
6. Given a profile fact marked sensitive, when a viewer opens the profile, then the value is hidden. Confirmed facts and estimates stay labeled separately.
7. Given approved material, when a member copies it into a draft, then the draft stores that text and nothing is submitted or sent.
8. Given a communication log entry, when it is saved, then it is stored as a local note and no email or SMS is sent.
9. Given a demo source and network off, when ingest runs, then fixture items are imported, duplicates are skipped, and provenance is stored. A real source with network off is not fetched.
10. Given a research run, when findings are produced, then each finding has a citation, confidence, date and pending review status. Accepting a finding does not change the opportunity until a member applies it.
11. Given a row in another workspace, when this workspace requests it, then the response is 404.
12. Fixture URLs use `meta.example`. No test opens a network connection.

## Test plan

- Unit: scoring, eligibility questions, deadline windows, RSS parse, fingerprint dedupe, finite amounts.
- API: existing CRUD plus new optional fields.
- Page: dashboard sections, workbench actions, profile sensitivity, source ingest with network off, finding review, CSRF, viewer read-only.
- Migration: 0043 up, down, up on SQLite, existing opportunity rows survive.

## Rollout

- Feature flag: `CONNECTOR_ALLOW_NETWORK` default false. `OPPORTUNITIES_AI_ENABLED` default false.
- Migration plan (expand, migrate, contract): additive columns on `opp_opportunities` and new `opp_*` tables in revision `0043_opp_engine`. Revises `0042_re_acquisition_workbench`. No column drop or rename.

## Open questions (must be empty or answered before build)

- Legacy kinds grant, loan, business and land stay valid. New kinds cover the requested categories. Extra categories can also be stored as a comma-separated list.
- Legacy statuses stay valid so existing imports and forms keep working. New lifecycle statuses are added beside them.
- Probability of success is never estimated by the app. A blank value stays unknown and produces a question.

## Permission boundary

The assistant may:

- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [x] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

## Verification evidence

- Baseline command and result (`make check` or `STRICT=1 make check`): filled in the review post after the run.
- Focused test command and result: `pytest platform_app/apps/opportunities`
- Lint / type / migrations / secrets: `make check`
- Manual / user-path check: covered by page tests.

## AI contract pointer

For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
