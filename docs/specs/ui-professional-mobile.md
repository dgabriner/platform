# Spec: professional and mobile UI pass

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** core (templates, CSS, navigation) plus read-only home cards in each app
- **Risk tier:** T2   **Date:** 2026-10-09

## Outcome (one sentence, observable)

On a phone at 390px and on a desktop, Hello DB has one shared layout, a home page of per-app summary cards, and fixture numbers marked Example.

## Why now

The shared pages still looked like a bakery sketch: a long nav, wide tables, and demo prices that could be read as live.

## Scope
- In: shared CSS and base navigation, `/home` summary cards, example badges on fixture and demo-seed values, plain empty and error copy, screenshots.
- Out (non-goals): model or migration changes, live connectors, merging.

## Allowed paths
- `platform_app/core/` templates, CSS, JS, `home_cards.py`, `home_view.py`, `example.py`
- `platform_app/apps/*/home_card.py` and `home_summary` hooks
- App templates for badges and the duplicate task due-date field
- `docs/specs/ui-professional-mobile.md`, `tests/test_ui_home.py`

## Forbidden
- Cross-app imports, live API calls in tests, schema changes

## Data and sources (if any)
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| Demo seed and fixtures already in the repo | local database only | none | Example data, not a market feed |

## Acceptance criteria (testable)
1. Given a signed-in member, when they open `/home`, then they see a card for each enabled app plus watchlists, alerts, and inbox, and each card links into that area.
2. Given a phone width of 390px, when the menu is closed, then the page does not scroll sideways, nav links are behind a Menu control, and controls are at least 44px tall.
3. Given a holding or series from the demo seed or a fixture, when it is shown, then the series meta has `example: true` where the row is a series, and the page shows an Example badge plus `data-meta="example"`.
4. Given a holding the user typed that is not marked fake, when it is shown, then the card has no Example badge.
5. `make check` passes. Postgres is reported if that profile is missing.

## Test plan
- Unit: `tests/test_ui_home.py`
- E2E: existing Playwright smoke stays green
- Screenshots: `scripts/ui_screenshots.py` writes local PNGs at 390px and 1280px. They are git-ignored and not committed. Proof copies are on the shared box at `/workspace/hello-db-status/proof/screenshots/ui-pro/`.

## Rollout
- Feature flag: none. The home page is additive. The brand link is unchanged.
- Migration plan: none

## Open questions (must be empty or answered before build)

None. The brand link stays on the first app home because existing tests assert that href. Home is a nav item and `/home`.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [ ] Install dependencies (normally unchecked)
- [x] Use network access (normally unchecked) for pip and Playwright only
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

Push is requested by the task (open a PR, do not merge).

## Verification evidence
- Base: Origin main `b215dd5202418e4ca62bee21b44883b24e215c7d` (past `0c60db8`).
- Baseline command and result: `make check` on this rebased tip passed on SQLite (exit 0). SKIPPED: test-pg (no .env.postgres), secrets (gitleaks not installed). Postgres is not installed on this box.
- Focused test command and result: `pytest tests/test_ui_home.py` passed before the full suite. The full SQLite pytest run inside `make check` reached 100% with no failures.
- Lint / type / migrations / secrets: ruff passed, hooks-test 113/113, `flask db check` reported no new upgrade operations, gitleaks skipped.
- Manual / user-path check: `python scripts/ui_screenshots.py` wrote 20 shots and reported no sideways scroll at 390px. The PNGs are not committed. Copies are on the shared box at `/workspace/hello-db-status/proof/screenshots/ui-pro/`.

## AI contract pointer
For the fuller AI change-contract template (team corpus, not in this repo) see `/workspace/ai-development-upgrade/11-templates/change-contract.md`.
