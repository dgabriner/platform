# Job queue (`platform_app/core/jobs`)

A database-backed queue (table `jobs`), no Redis. Register a task with `@job("name")`, queue it
with `enqueue("name", **payload)`, and run due jobs with `flask worker` or the in-process
scheduler (`SCHEDULER_ENABLED=true`). Failed jobs retry with exponential backoff up to
`max_attempts`, then alert. An exception with `retryable = False` (for example a refresh that
hit a connector `PermanentError`: an oversized, unreadable, or refused response) ends the job as
`failed` on the first attempt, with the same alert.

## Claims: how a worker takes a job

`claim_job(session, names)` marks the oldest due `queued` job whose task is enabled as
`running` and returns its id. It does not commit; `run_pending()` commits right away, which
ends the claim transaction.

* **Postgres** (several workers): one statement,
  `UPDATE jobs SET status='running' ... WHERE id = (SELECT id FROM jobs WHERE status='queued'
  AND run_at <= now ... ORDER BY run_at, id LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING id`.
  A row that another worker is claiming is skipped instead of waited for, so workers never
  block each other and two workers never get the same job. Tested in
  `tests/test_job_claims.py` (one connection holds its claim lock while a second claims, plus 4
  threads claiming 24 jobs) and `tests/test_two_process_workers.py` (two real OS processes:
  one holds its claim open, the other must skip that row at once under a `lock_timeout`). All
  run only on Postgres.
* **SQLite** (one worker): SQLite has no row locks and no `SKIP LOCKED`. Candidates are tried
  with a guarded `UPDATE jobs ... WHERE id = ? AND status = 'queued'`, so a job is still never
  claimed twice, but writers queue up on the database lock. Use SQLite for tests and single
  worker setups only.

Connector limits are shared across workers too: the daily budget (`connector_budgets`) and the
short-window rate limit (`connector_rate_limits`, see "Shared rate limits" in `docs/data.md`).
So on Postgres more than one `flask worker` is fine; on SQLite keep one.
