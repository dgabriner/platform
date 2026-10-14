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
