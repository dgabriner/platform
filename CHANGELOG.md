# Changelog

## Unreleased

- `scripts/strict_run.sh` runs the seconds-long lessons index and hooks test before the long SQLite and Postgres STRICT runs and stops on the first failure, and every run, merging or not, appends one PASS or FAILED line with the full SHA to `proof/merge-results.log` (strict-fast-fail).
