# Changelog

## Unreleased

- `flask jobs tick` does one cron pass for hosts with no worker: due series refreshes, the nightly digest and daily alert check once per local day after `NIGHTLY_HOUR`, then due jobs, with one summary line and exit 1 only when a step crashed; `flask backup` writes to `BACKUP_DIR` when set, takes `--prefix`, and `--keep N` prunes only older `nightly-<utc>` backups; DreamHost step 7 uses both (p0-jobs-tick).
- `update.sh` gives up on a stalled GitHub fetch after 120 seconds with no data (`PLATFORM_GIT_STALL_SECONDS`) and runs git with stdin from `/dev/null`, so a hung remote fails fast instead of holding the lock; the update tests run with a 180 second cap that reports `update.log` when hit (d1-dreamhost-shared).
- Run Platform Base on DreamHost shared hosting through FastCGI with SQLite, a private settings file, refusal of placeholder or short secret keys, HTTPS only cookies and invite only sign up (d1-dreamhost-shared).
- Deploy to DreamHost with a server side `update.sh` that pulls only the SHA Danny pins in `~/platform-data/deploy-sha` (never the tip of main) from a private GitHub repo over HTTPS with a read only token, reads `platform.env` with the same python-dotenv parser as the app, never migrates without a SQLite backup, backs up, migrates and swaps atomically, latches from its first change until full success (so a failed or killed run stops cron until Danny clears it), and rolls back without migrations via `--rollback` only when the database is at that release's head, since the agent box cannot SSH out (d1-dreamhost-shared).
