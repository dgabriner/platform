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

## Cron instead of a worker: `flask jobs tick`

On a host with no long running process (DreamHost shared, `SCHEDULER_ENABLED=false`), run
`flask jobs tick` from cron every 15 minutes. One pass does what the scheduler does: `enqueue_due()`
for due `series_schedules`, then, once the local hour in `DISPLAY_TZ` is at or after
`NIGHTLY_HOUR`, `nightly_digest` (key `nightly_digest:<local date>`) and the daily alert check
(key `evaluate_alerts:nightly:<local date>`), then `run_pending()`. The keys are the scheduler's
own, so a tick and a worker on the same database still enqueue each once a day. It prints one
line (`jobs tick: refreshes=0 nightly=queued alerts=queued ran=2 errors=none`) to stdout. A step
that raises is logged as usual (app log records go to stdout), and the command also writes
`jobs tick: step <name> failed (<exception type>)` and the traceback, redacted by `redact_text` (URL passwords, `password=`/`passphrase=`/`api_key=`/`token=`/`secret=`/`key=` values in `=`, `:` header and JSON shapes, Bearer, Basic and other `Authorization:` credentials such as `token ghp_...`, GitHub tokens, SQL bound parameters up to the end of their line; one test per shape plus 100KB timing tests in `tests/test_redaction_shapes.py` and 1MB and two size timing tests in `tests/test_redaction_lows_2.py`), to stderr, so cron
mails it even when stdout goes to `jobs.log`. The later steps still run; then the command exits 1.
A job that fails is retried and alerted as usual and does not change the exit code. `nightly=exists`
means the day's job was already there, including when another tick inserted it a moment earlier.
Two ticks at once never run a job twice: the claim never hands a running job to a second tick, and
on SQLite the guarded `UPDATE ... WHERE status = 'queued'` is what stops a double claim when both
ticks read the same candidate (`tests/test_jobs_claim_race.py`). Still, cron wraps the tick in
`flock -n ~/platform-data/jobs.lock`, so a slow tick is never joined by the next one (which could
wait on the SQLite write lock, hit "database is locked" and exit 1). The skipped tick prints nothing,
so cron sends no mail. Spec: `docs/specs/p0-jobs-tick.md`.
