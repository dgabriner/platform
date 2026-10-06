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
