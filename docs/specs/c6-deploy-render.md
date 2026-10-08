# C6 Deploy: Render staging (prepare only)

* **Requested by:** Danny (report section 8, row 6)   **Owner (builder):** Coder
* **App:** core (deploy config)   **Risk tier:** T3 (deploy, secrets, paid plans)   **Date:** 2026-10-07

## Goal
Prepare everything Danny needs to stand up a Render staging stack (web, worker, Postgres with PostGIS) that auto deploys from `main`, without deploying anything. Danny approves and clicks; agents never create Render resources, push, or handle secret values.

## Acceptance
1. `render.yaml` Blueprint: one Docker web service running gunicorn (`gunicorn.conf.py`, `wsgi:app`), one Docker background worker running `flask --app wsgi worker`, one Render Postgres 17, one shared env group. Web `preDeployCommand` runs migrations; web `healthCheckPath` is the existing public `/health`.
2. PostGIS: `deploy/predeploy_db.py` runs `CREATE EXTENSION IF NOT EXISTS postgis` on Postgres before `flask db upgrade` (no migration, so SQLite tests are unchanged), and refuses a non Postgres URL when `REQUIRE_DB_ENGINE=postgresql`.
3. Secrets (`SECRET_KEY`, connector keys) are `sync: false`; no secret value is in any file. No `DEV_OWNER_PASSWORD`, no `ALERT_WEBHOOK_URL`. (C6b changed `SECRET_KEY` to `generateValue: true` in the shared env group; see `c6b-deploy-followup.md`.)
4. Staging builds from `main` with `autoDeployTrigger: "off"` (manual deploys only, so an Origin sync never deploys without Danny's go-ahead), stays offline (`CONNECTOR_ALLOW_NETWORK=false`, `WORLDDATA_BROWSER_LIVE_FETCH=0`, schedules seeded paused) and runs jobs only in the worker.
5. Plans are the cheapest that work, checked against Render's docs on 2026-10-07: services `0.5c-512mb`, database `0.1c-256mb` with 5 GB.
6. `docs/deploy.md`: checklist, rollback plan (Render rollback, migration downgrade policy, backup before risky migrations), env vars and secrets, cost, what stays off, open decisions.
7. `tests/test_render_blueprint.py` (offline, in `make check`): the Blueprint parses; commands, scripts, health path and CLI commands exist; every env name is read by repo code; references resolve; secrets are `sync: false`; staging guards hold; `deploy/predeploy.sh` runs twice cleanly on a throwaway SQLite file and refuses SQLite when Postgres is required.

## Out of scope
Creating the Render account or services, pushing, a production stack, custom domains, live refresh, off host nightly backups (a Render cron job is a later T3), CI changes.

## New dependency
`PyYAML` in `requirements-dev.txt` only, so the test can parse `render.yaml`. Not installed in the Docker image.
