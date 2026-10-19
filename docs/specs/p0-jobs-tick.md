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
  - `flask jobs tick`: one pass of what the scheduler does. Call `enqueue_due()` for due `series_schedules`. Once the local hour in `DISPLAY_TZ` is at or after `NIGHTLY_HOUR`, enqueue `nightly_digest` with dedupe key `nightly_digest:<local date>` and the daily alert check with its existing key `evaluate_alerts:nightly:<local date>` (the same pair the scheduler's nightly job enqueues). Then run due jobs with `run_pending()`. Print one summary line to stdout. A step that raises is logged, its name, exception type and redacted traceback go to stderr, the other steps still run, and the command exits 1; a job that fails is the job system's business (retry, alert) and does not change the exit code.
  - `flask backup`: the default directory is `BACKUP_DIR` when set, else `backups/` in the code folder as today. `--prefix NAME` (default `hello-db`, lower case letters, digits, `_` and `-`) names the file `<prefix>-<utc stamp>.<ext>`. `--keep N` (N at least 1), after a successful backup, deletes all but the newest N files in that directory whose names match `nightly-YYYYMMDDTHHMMSSZ.sqlite` or `.dump`. Nothing else is ever pruned: not `hello-db-*`, not the `platform-*-before-*.db` copies `update.sh` writes, not symlinks, not directories, not `.partial` files, not names with non ASCII digits. The file just written is never pruned and counts as the newest of the N (p0-jobs-tick-lows). `--keep` needs `--prefix nightly` and refuses `--dest`.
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
6. Tick prints exactly one summary line on stdout (app log records still follow `LOG_LEVEL` and `LOG_JSON`, as for every command) and exits 0 when the steps succeed, even if a job failed. When a step raises, the later steps still run, for each crashed step its name and exception type and then its traceback, passed through the same `redact_text` the JSON log uses, go to stderr (so cron mails it), and it exits 1.
7. (p0-jobs-tick-lows) Given a `nightly-<stamp>` name written with non ASCII digits and a `nightly-<stamp>` file stamped in the future, when `flask backup --prefix nightly --keep 1` runs, then the file just written remains, the lookalike is untouched, and the future stamped file is pruned. `--keep` with `--dest`, or without `--prefix nightly`, is refused. Missing parent folders of `BACKUP_DIR` are made mode 700 under umask 000.
8. (p0-jobs-tick-lows) Given two processes on one SQLite file (rollback journal and WAL) held at a barrier after the claim's candidate SELECT, then each claims a different job; without the guarded `UPDATE`'s status check both claim the same one.
9. (p0-jobs-tick-lows) A tick that loses the insert race for the day's job reports `exists`, not `queued`. A step that leaves rows in the session and raises leaves nothing behind (the step is rolled back). The DreamHost tick cron line runs under `flock -n ~/platform-data/jobs.lock`.

## Test plan
- Unit: `tests/test_jobs_tick.py` (criteria 1, 2, 3, 6, 9), `tests/test_backup_dir.py` (4, 5, 7), `tests/test_jobs_claim_race.py` (8), `tests/test_dreamhost_entry.py` (criterion 9, the cron line). Each guarantee gets a mutant that removes its check; results in `hello-db-status/proof/p0-jobs-tick-mutants.log`.

## Rollout
- No flag: both commands are opt in from cron. No migration.

## Open questions (must be empty or answered before build)
- None. Decided: tick also enqueues the daily alert check, because the nightly scheduler job it replaces on DreamHost does; `--keep` matches only the exact stamp pattern so a hand named `nightly-*` file is never deleted.
