# Setup and commands (moved from AGENTS.md)

Read when setting up a worktree or choosing which check to run. Moved verbatim from AGENTS.md on 2026-10-13.

## Setup and commands
```
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
cp .env.example .env                       # never commit .env
flask --app wsgi db upgrade
ENV_FILE=.env.postgres flask --app wsgi db upgrade   # Postgres profile (start it with: pg_ctlcluster 17 main start)
make check                                 # ruff, guard hook cases, pytest on SQLite and Postgres, single-head and drift check, gitleaks. Run before every review.
STRICT=1 make check                        # same, but any SKIPPED gate fails. Use this for review evidence.
make hooks-test                            # runs sample commands through the Cursor shell guard hook
pytest -m "not e2e"                        # fast suite
pytest -m e2e                              # Playwright smoke (skipped if Chromium is missing)
```

## Also on main
The block above is only setup and the check gate. These other commands are on main; the pages named here are canonical, so this list does not repeat their rules.

- `make demo` and `make demo-stop`: README.md (local demo on port 5056 and up)
- `make backup`, `make restore FILE=... CONFIRM=yes`, and `flask backup`: `docs/backups.md`
- `flask jobs tick`: `docs/jobs.md` and `docs/specs/p0-jobs-tick.md`
- `flask starter-data`: `docs/specs/p0-starter-data.md`
- `scripts/strict_run.sh` and `scripts/merge_reviewed.sh`: `docs/specs/auto-merge-reviewed.md`
- `scripts/post_deploy_check.py`: `docs/deploy-dreamhost.md` (box-side health and pin check for Live)
- `scripts/box_restore.sh`: repairs Postgres 17, PostGIS, make, gitleaks and the venv after a box reset (run `--help` for flags)
- `GET /version`: `docs/specs/version-endpoint.md`
