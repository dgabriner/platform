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

- **Date:** 2026-10-05  **Source:** p2.7-job-scale (rebuilt on main 5023a6a)
  **Observation:** p2.7-job-scale and p2.7-followups were built in parallel and both added a raw payload archive and a per-connector request counter (`connector_rate_limits.total_calls` next to `connector_budgets`). The rebuild dropped the branch's DB archive and counter for main's versions and renumbered its migrations twice. Separately, the two-process SKIP LOCKED test was checked by removing `skip_locked=True`: the second process then failed with `LockNotAvailable` under its `lock_timeout`, so the test really guards the claim.
  **Proposed lesson:** when two open branches touch the same area on the board, name one owner per shared table or module before coding; and show every concurrency test failing against a deliberately broken implementation before review.
  **Seen before:** the concurrency half was proposed in the interrupted p2.7-job-scale restack (not merged). Curator: consider a line in `docs/branching.md`.

- **Date:** 2026-10-06  **Source:** p2.8-cache-redaction
  **Observation:** P2.7's HTTP cache redacted only the `url` column, so a vendor that echoes the request (body or headers) would have put the API key in `connector_http_cache`; and a cache hit stamped observations with "now". Both were caught in review, not by a test, because the existing tests used keys with no special characters and never looked at headers or bodies.
  **Proposed lesson:** anything that persists a response (archive, cache, log) redacts every field it stores and is tested with a key full of URL-special characters, asserting the key in raw, quote() and quote_plus() form appears nowhere in the stored row; and any reuse of stored data carries its original timestamp.
  **Seen before:** P2.6 (redact() learned the quote()/quote_plus() forms). Curator: consider a line in `.cursor/rules/20-connectors.mdc`.

- **Date:** 2026-10-06  **Source:** p3.0-watchlists-alerts
  **Observation:** Moving Commodities Tracker's alert_above / alert_below onto core alert rules had three write paths (pages, API, /admin). Syncing from each view would have missed /admin, so the sync lives in mapper events on the model and writes the core table through the flush connection (ORM adds are not allowed inside flush events). Separately, "fire once" needed two guards: an `armed` flag for re-arm after the condition clears, and a unique (rule_id, observation_date) key so a re-armed rule or a racing worker cannot fire twice for one date.
  **Proposed lesson:** when an app's column is mirrored into a core table, sync it in mapper events (one place, every write path) and test it from a page, the API and a plain session commit; and any "notify once" feature backs its state flag with a unique key on what it deduplicates.
  **Seen before:** first time. Curator: consider a line in `docs/guides/how-to-add-an-app.md` once a second app uses managed rules (`flask new-alert-kind` is still planned).

- **Date:** 2026-10-06  **Source:** p2.9-bls-connector
  **Observation:** BLS answers errors (daily threshold, bad key, server trouble) with HTTP 200 and a status field, so the shared HTTP cache, which stores every 200, kept "threshold reached" and maintenance pages for the full cache_ttl and any retry inside that hour hit the cached error. Caught by the key-redaction test counting cache rows, not by design. Also the box's shared egress address had already spent the public BLS v1 quota (25/day), so no live recording was possible; fixtures were written from the docs.
  **Proposed lesson:** before adding a connector, check whether the vendor reports errors in the body of a 200; if it does, drop the cached answer when the connector raises (`HttpClient.discard_cached()`), with a test that the next call goes back to the network. Keyless public tiers are shared per address, so do not plan live checks against them from the box.
  **Seen before:** no. Curator: consider a line in `.cursor/rules/20-connectors.mdc`.

- **Date:** 2026-10-06  **Source:** p3.1-alerts-followups (Platform Reviewer on P3.0)
  **Observation:** The first Postgres race test put a two-party barrier right before the event insert and deadlocked: worker A's autoflushed `UPDATE alert_rules` held the rule's row lock, so worker B waited there and never reached the barrier. Production was already serialized by that lock; the unique key is the backstop. The final tests race two threads with a delay before the insert, and separately commit a competing event from another connection right before the insert to exercise the unique-key path; all were shown failing against deliberately broken code. Also: the 0024 backfill set every rule armed, which would have fired a burst for already-crossed thresholds, and fixing it needed a new data migration because 0024 was merged.
  **Proposed lesson:** a concurrency test documents which lock or key actually serializes the work and has one case per guard; and any backfill of stateful rows sets the state from current data, not a default.
  **Seen before:** p2.7-job-scale (show concurrency tests failing against a broken implementation). Curator: consider a line in `.cursor/rules/10-migrations.mdc` about backfilled state.
