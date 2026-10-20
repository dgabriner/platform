# Spec p0-jobs-tick: `flask jobs tick` and a backup directory for cron

- **Requested by:** Prime (PLAN_V1_TO_DEEP.md section 7, S2)   **Owner (builder):** Coder
- **App:** core
- **Risk tier:** T2   **Date:** 2026-10-19

## Outcome (one sentence, observable)
On DreamHost, where no `flask worker` runs, two cron lines every 15 minutes and once a night keep jobs, series refreshes, the nightly digest and database backups going without a long running process.

## Why now
Platform Base is live on platform.sourflour.org with `SCHEDULER_ENABLED=false`. The step 7 jobs line in `docs/deploy-dreamhost.md` only runs `flask jobs run`, so nothing enqueues the nightly digest, the daily alert check or due series schedules, and `flask backup` writes into the release folder, which each deploy replaces.

## Scope
- In:
  - `flask jobs tick`: one pass of what the scheduler does. Call `enqueue_due()` for due `series_schedules`. Once the local hour in `DISPLAY_TZ` is at or after `NIGHTLY_HOUR`, enqueue `nightly_digest` with dedupe key `nightly_digest:<local date>` and the daily alert check with its existing key `evaluate_alerts:nightly:<local date>` (the same pair the scheduler's nightly job enqueues). Then run due jobs with `run_pending()`. Print one summary line. A step that raises is logged to stderr, the other steps still run, and the command exits 1; a job that fails is the job system's business (retry, alert) and does not change the exit code.
  - `flask backup`: the default directory is `BACKUP_DIR` when set, else `backups/` in the code folder as today. `--prefix NAME` (default `hello-db`, lower case letters, digits, `_` and `-`) names the file `<prefix>-<utc stamp>.<ext>`. `--keep N` (N at least 1), after a successful backup, deletes all but the newest N files in that directory whose names match `nightly-YYYYMMDDTHHMMSSZ.sqlite` or `.dump`. Nothing else is ever pruned: not `hello-db-*`, not the `platform-*-before-*.db` copies `update.sh` writes, not symlinks, not directories, not `.partial` files.
  - `BACKUP_DIR=/home/DH_USER/platform-data/backups` in `deploy/dreamhost/platform.env.example`.
  - `docs/deploy-dreamhost.md` step 7: the update line, the tick line and a nightly backup line, with the cron `%` rule written down.
  - CHANGELOG line, `docs/jobs.md` and `docs/backups.md` notes.
- Out (non-goals): installing cron on the server (Danny, S1), changing `update.sh`, a version endpoint, off-host copies of backups.

## Allowed paths
- `platform_app/core/jobs/`, `platform_app/core/cli.py`, `platform_app/core/backup.py`, `platform_app/core/config.py`, `platform_app/core/alerts/evaluator.py` (optional `today` argument only)
- `tests/test_jobs_tick.py`, `tests/test_backup_dir.py`
- `docs/`, `deploy/dreamhost/platform.env.example`, `CHANGELOG.md`

## Forbidden
- Cross-app imports, live API calls in tests, a new setting that already exists under another name (`NIGHTLY_HOUR`, `DISPLAY_TZ` are reused), touching `deploy-sha`, `update.sh` or any server.

## Acceptance criteria (testable)
1. Given `NIGHTLY_HOUR=2` in `America/Los_Angeles`, when tick runs at 01:45 local, then no `nightly_digest` job exists; when tick runs at 02:00, 02:15 and 23:45 the same local day, then exactly one `nightly_digest` job exists with key `nightly_digest:<that date>`; the next local day at 02:00 adds a second one.
2. Given an enabled series schedule whose `next_run_at` has passed, when tick runs, then a `refresh_series` job is enqueued and run in that same tick (status `done`, fixtures only, network off).
3. Given two ticks at once against one SQLite file, each with its own session, then a due job runs exactly once (the second tick starts while the first is inside the job).
4. Given `BACKUP_DIR` set, when `flask backup` runs with no `--dest`, then the file lands in `BACKUP_DIR` with mode 600 and the directory is mode 700. Without `BACKUP_DIR` the default path is unchanged.
5. Given `nightly-*` backups, `hello-db-*` backups, a `platform-*-before-*.db` file and an odd `nightly-notes.txt`, when `flask backup --prefix nightly --keep 2` runs, then only the oldest well formed `nightly-*` backups are removed, the newest two remain, and every other file is untouched. `--keep 0` is refused.
6. Tick prints exactly one summary line on stdout (app log records still follow `LOG_LEVEL` and `LOG_JSON`, as for every command) and exits 0 when the steps succeed, even if a job failed. When a step raises, the later steps still run, one line per crashed step goes to stderr (step name and exception type only, so cron mails it with no secret in it), and it exits 1.

## Test plan
- Unit: `tests/test_jobs_tick.py` (criteria 1, 2, 3, 6), `tests/test_backup_dir.py` (4, 5). Each guarantee gets a mutant that removes its check; results in `hello-db-status/proof/p0-jobs-tick-mutants.log`.

## Rollout
- No flag: both commands are opt in from cron. No migration.

## Open questions (must be empty or answered before build)
- None. Decided: tick also enqueues the daily alert check, because the nightly scheduler job it replaces on DreamHost does; `--keep` matches only the exact stamp pattern so a hand named `nightly-*` file is never deleted.
