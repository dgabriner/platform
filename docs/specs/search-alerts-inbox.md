# Spec: Search, alerts and inbox that work

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** core (search, alerts, notify) plus app search and alert hooks
- **Risk tier:** T3   **Date:** 2026-10-09

T3 because the change can send email when configured. The flag defaults off, `TestingConfig` forces it off, and this branch is not merged. The schema and core changes would be T2 on their own.

## Outcome (one sentence, observable)

A signed-in workspace member can search every enabled app and open the matching row, create a thesis or task alert that fires into the inbox once, and leave email off unless SMTP is configured.

## Why now

Search linked most apps to home pages and skipped tasks, linked series, and news. Alerts covered series prices only. Thesis signal and task due dates had no rule, and inbox rows for series always opened `/alerts/`.

## Scope
- In: type labels and direct links (including tasks, series links, news); thesis signal and task due rules with pause and test; inbox source links; optional email digest off by default; additive migration `0035_subject_alerts_signal`.
- Out (non-goals): watchlist behavior changes, large template or CSS restyle, SMS or webhook, making subject rules available on the series API, trigram or full text indexes.

## Allowed paths
- `platform_app/core/search`, `platform_app/core/alerts`, `platform_app/core/notify`, `platform_app/core/jobs`, `platform_app/core/models`, `platform_app/core/api/search.py`, `platform_app/core/config.py`
- `platform_app/apps/*/search.py`, `platform_app/apps/*/alerts.py`, thesis signal column and the small templates those pages already use
- `migrations/versions/0035_subject_alerts_signal.py`, `tests/`, `docs/search.md`, `docs/alerts.md`, `.env.example`

## Forbidden
- Cross-app imports, live API calls in tests, hard-coded personal preferences, dropping or renaming columns, enabling the email flag by default

## Data and sources (if any)
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| none | workspace rows already in the database | search cap 20 per source; digest cap 30 lines | n/a |

## Acceptance criteria (testable)
1. Given a commodity, holding, listing, recipe, project, task, thesis, linked series, and news row in the workspace, when the user searches a distinctive token, then each hit shows its type label and a URL that opens that row (task and news URLs include an anchor).
2. Given a thesis signal rule, when the signal is evaluated the first time, then no inbox row is written; when the signal later changes, then one inbox row links to the thesis, and a repeat of the same transition does not add another.
3. Given a task due rule with window N, when a task is due in N days, then it fires once; a task due in N+1 days, a done task, and a task with no due date do not fire; the same due date does not fire twice.
4. Given the email flag off, when nightly runs, then no SMTP client is opened and the job result stays `{pruned_jobs: 0}`. With the flag on but no host or From, nothing is sent. With host and From, unread rows are the only ones included.
5. Given seeded thesis children and an inbox row at `0034_pf_cmd_pro`, when migration 0035 upgrades, downgrades, and upgrades on SQLite, then those rows remain and `PRAGMA foreign_key_check` is empty.

## Test plan
- Unit: `tests/test_search.py`, `tests/test_search_core.py`, `tests/test_search_direct.py`, `tests/test_subject_alerts.py`, `tests/test_email_digest.py`, `tests/test_migration_0035.py`
- API: existing search API tests, item `type` included
- E2E (if UI): page create, pause, and test of a task rule in `tests/test_subject_alerts.py`

## Rollout
- Feature flag: `ALERT_EMAIL_DIGEST` default off. Host and From must also be set before any send.
- Migration plan (expand, migrate, contract): additive tables and nullable columns only. No contract step.

## Open questions (must be empty or answered before build)

None. Subject rules stay off the series API so `series_id` stays required. The first thesis evaluation baselines without firing.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [ ] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

## Verification evidence
- Baseline command and result (`make check` or `STRICT=1 make check`): `VENV=.venv/bin make check` passed after rebase onto `b215dd5202418e4ca62bee21b44883b24e215c7d`. SKIPPED: test-pg (no `.env.postgres`), secrets (gitleaks not installed). Alembic reported one head and no model drift.
- Focused test command and result: search, subject alerts, email digest, and migration 0035 passed on SQLite before the full gate.
- Lint / type / migrations / secrets: ruff E9,F clean; `flask db check` clean; gitleaks skipped.
- Manual / user-path check: Flask test client covers create, pause, test, and inbox links. No browser pass.

## AI contract pointer
For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
