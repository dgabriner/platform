# Lessons inbox (append only; the weekly curator processes and clears it)

Format, one entry per line block:

- **Date:** YYYY-MM-DD  **Source:** branch@SHA / incident / review comment / Danny feedback
  **Observation:** what happened, with evidence link
  **Proposed lesson:** one sentence, phrased as a checkable rule
  **Seen before:** link or "first time"

- **Date:** 2026-10-05  **Source:** p2.2-app-ui@c321cbd review (Platform Reviewer, High)
  **Observation:** `enable_sqlite_foreign_keys()` also fired during `flask db upgrade/downgrade`. An Alembic batch rebuild on SQLite (copy, DROP, rename) then cascaded and deleted every child row; reproduced with parent plus cascading child, 0 children left. P2.5's `0020` downgrade would have wiped tasks and meal plan entries.
  **Proposed lesson:** SQLite migrations run with `foreign_keys=OFF`, and any batch rebuild of a parent table ships with a child-survival test.
  **Seen before:** first time. Already promoted to `.cursor/rules/10-migrations.mdc` and `.cursor/BUGBOT.md` (p1.15-sqlite-fk-rule) at Reviewer's request because the bug was reproduced. Fix: p2.2-app-ui@ccd472d (`sqlite_foreign_keys()` in env.py, `tests/test_migration_sqlite_fk.py`). Curator: confirm, nothing else to promote.

- **Date:** 2026-10-05  **Source:** p2.7-followups (Platform Reviewer lows on P2.3 and P2.5)
  **Observation:** A shared counter that commits on its own connection (the daily budget claim) also commits the caller's flushed writes when tests run on in-memory SQLite, because the pool hands out one shared connection. `refresh_series` used to apply metadata before fetching observations, so a mid-run failure would have left half a refresh committed in tests and not in production.
  **Proposed lesson:** Code that does HTTP plus database writes fetches everything first and writes after, so side-channel commits (budget, rate limit) never meet pending session writes.
  **Seen before:** p2.7-job-scale's DbRateLimiter docstring notes the same trap. Curator: consider a rule line in 20-connectors.mdc.
