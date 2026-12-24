# Spec: Opportunities app

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** opportunities
- **Risk tier:** T2   **Date:** 2026-10-09

## Outcome (one sentence, observable)

A workspace member can track grants, loans, business leads and land leads, see deadlines in the next 30 days grouped by type, and import a capped CSV, with a dashboard card and no network calls.

## Why now

Real Estate Watch covers parcels. Grants, loans and business leads need the same workspace, next to that app, without a new service.

## Scope

- In: `platform_app/apps/opportunities`, migration `0037` only, home page, CSV import, `home_summary` dashboard card, API and admin from `flask new-feature`, tests.
- Out (non-goals): live fetches of source URLs, search index changes, alerts, SMS or email, any migration other than 0037. Later engine work is in `docs/specs/opportunities-engine.md`.

## Allowed paths

- `platform_app/apps/opportunities/**`
- `migrations/versions/0037_opp_opportunities.py`
- `docs/specs/opportunities-app.md`
- `README.md` (app table row)
- `tests/test_migration_0024.py` (single-head assertion moves to 0037; the 0024 through 0030 chain is unchanged)

## Forbidden

- Cross-app imports, live API calls in tests, secrets, a second migration, edits under another app.

## Data and sources (if any)

| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| CSV upload | member POST `/opportunities/import` | 256 KiB, 500 rows | User supplied. Fixture file is fake and marked meta.example. |
| Source URL column | stored text only | max 1000 characters, http or https | Never fetched. |

## Acceptance criteria (testable)

1. Given a signed-in viewer, when they open `/opportunities/`, then deadlines from today through 30 days are listed and opportunities are grouped by grant, loan, business and land.
2. Given a member, when they POST a CSV over 256 KiB or 500 rows, then the import is refused. A bad line is reported and the other lines import.
3. Given amounts, when they are parsed, then `parse_finite` is used if `platform_app/core/numbers.py` exists, otherwise non-finite values are rejected with `math.isfinite`.
4. Given `/dashboard`, when the app is enabled, then a `home_summary` card shows the upcoming count and counts by type.
5. Given a row in another workspace, when this workspace requests it, then the response is 404.
6. Given any HTML POST, when the CSRF token is missing and CSRF is on, then the response is 400. Viewers cannot write. Members can.
7. Fixture and seed URLs use `meta.example`. No test or import opens a network connection.

## Test plan

- Unit: amount parsing, 30-day window, CSV line errors and caps.
- API: generated CRUD plus amount range and bad URL rejected with 422. Other workspace returns 404.
- Page: home grouping, dashboard card, CSRF, member create, CSV upload.

## Rollout

- Feature flag: none. The app follows `ENABLED_APPS` like the other apps (default on).
- Migration plan (expand, migrate, contract): one new table `opp_opportunities` in revision `0037_opp_opportunities`. No existing table is rebuilt.

## Open questions (must be empty or answered before build)

- Owner area labels with spaces and a slash are stored as `sf_lv`, `sf_state`, `farm`, `personal` and shown as SF/LV, SF State, Farm, Personal. CSV accepts either form.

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
- Manual / user-path check: covered by page tests (no browser session in this run).

## AI contract pointer

For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
