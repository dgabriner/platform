# Deploy to Render (C6, staging)

Risk tier: **T3**. Nothing in this repo deploys by itself. Danny creates the Render Blueprint by hand after he approves this checklist. Agents never create Render accounts or services, never push, and never paste secrets.

Files:

| File | What it does |
|---|---|
| `render.yaml` | Render Blueprint: one web service, one background worker, one Render Postgres with PostGIS, one shared env group. All of it is the **staging** stack, built from `main` |
| `deploy/predeploy.sh` | The web service `preDeployCommand`: database check and PostGIS, `flask db upgrade`, then the offline seed when `SEED_ON_DEPLOY=1` |
| `deploy/predeploy_db.py` | Refuses a non Postgres `DATABASE_URL` when `REQUIRE_DB_ENGINE=postgresql`, then runs `CREATE EXTENSION IF NOT EXISTS postgis` |
| `tests/test_render_blueprint.py` | Offline check run by `make check`: the Blueprint parses, every command and env name exists in the repo, secrets are `sync: false`, staging stays offline, and `predeploy.sh` runs twice cleanly on a throwaway SQLite file |

## What gets created

| Resource | Render name | Plan | Command |
|---|---|---|---|
| Web service (Docker) | `hello-db-staging-web` | `0.5c-512mb` (0.5 CPU, 512 MB) | `gunicorn -c gunicorn.conf.py wsgi:app`, health check `GET /health` |
| Background worker (Docker) | `hello-db-staging-worker` | `0.5c-512mb` | `flask --app wsgi worker` (job queue poller, data schedules tick, nightly digest) |
| Render Postgres 17 | `hello-db-staging-db` | `0.1c-256mb` (256 MB RAM), 5 GB disk | PostGIS enabled by the pre deploy step |
| Env group | `hello-db-staging-common` | none | Shared, non secret settings for both services |

Both services build the repo `Dockerfile` from branch `main`. Auto deploy is off (`autoDeployTrigger: "off"`), so a commit or an Origin sync never deploys by itself; each deploy is a manual Deploy click after Danny's go-ahead (T3). The region is `oregon` for all three, so they talk over Render's private network.

How a deploy runs:

1. Render builds the Docker image once per service.
2. On the web service only, Render runs `sh /app/deploy/predeploy.sh` on a separate instance: check the engine, ensure PostGIS, `flask db upgrade`, `flask seed` (staging). If any step fails, the deploy stops and the previous deploy keeps serving.
3. Render starts the new web instance and switches traffic once `GET /health` answers 200 (it checks the database with `SELECT 1`).
4. The worker restarts on the same commit. It does not migrate. Because migrations stay additive (expand, migrate, contract), a worker on new code and old schema for a minute, or old code and new schema, keeps working.

The image entrypoint (`deploy/entrypoint.sh`) migrates and seeds on start when `RUN_MIGRATIONS=1`. The Blueprint sets `RUN_MIGRATIONS=0` for both services, so on Render the entrypoint only runs the command and migrations happen exactly once per deploy, in the pre deploy step.

## Checklist for Danny

Before you start:

1. Approve this change (T3) and decide the open items in "Decisions" below.
2. Make sure the commit with `render.yaml` is on the hosted `main` branch Render will watch (today that is the Origin sync; the box repo is local only). Auto deploy is off, so a later push or sync to that `main` does not redeploy staging; each deploy is a manual **Manual Deploy** click after your go-ahead.
3. Generate one `SECRET_KEY` on your own machine and keep it in your password manager:
   `python3 -c "import secrets; print(secrets.token_urlsafe(48))"`

In Render:

4. Sign in to Render (Hobby workspace, $0 per month) and add a payment card. The paid plans above need it.
5. Connect the Git provider that hosts the repo (GitHub, GitLab, Bitbucket or Cursor Origin beta) and give Render access to this one repo only.
6. Optional: run `render blueprints validate render.yaml` with the Render CLI (v2.7.0 or later). The file already passes Render's published JSON schema (checked Oct 7, 2026).
7. Dashboard: **New > Blueprint**, pick the repo and branch `main`, Blueprint path `render.yaml`.
8. When Render asks for the `sync: false` values:
   * `SECRET_KEY` on `hello-db-staging-web`: paste the key from step 3.
   * `SECRET_KEY` on `hello-db-staging-worker`: paste the **same** key.
   * `FRED_API_KEY`, `EIA_API_KEY`, `USDA_NASS_API_KEY`, `TIINGO_API_KEY`, `BLS_API_KEY` on the worker: leave all blank. Staging never calls these APIs.
9. Review the plan list Render shows (two `0.5c-512mb` services, one `0.1c-256mb` database with 5 GB) and click **Apply**. This is the step that starts billing.
10. Wait for the database to show Available, then the first web deploy. The pre deploy log should end with `PostGIS ... ready`, the Alembic upgrade to head, and `Skipping dev owner`.

After the first deploy:

11. Open `https://hello-db-staging-web.onrender.com/health` (or the URL Render shows). Expect HTTP 200, `"env": "staging"`, `"dialect": "postgresql"`.
12. Create your owner account from the web service **Shell** tab (paid services have one):
    `flask --app wsgi create-user YOUR_EMAIL --role owner`
    It prompts for the password. Staging never creates the default dev owner.
13. Sign in, click around (Commodities, Portfolio, World Data, alerts inbox). Data is the offline demo seed.
14. Check the worker log shows `Worker polling every 5s` and no errors.
15. Recovery drill (report section 8 acceptance): on the database **Recovery** page click **Create export**, download it, and restore it into a scratch database with the `pg_restore` command Render shows. Note the date in the BOARD row.
16. Set a Render notification (email) for failed deploys, and an uptime monitor on `/health` if you want one outside Render.
17. Check the first invoice preview after a few days against "Cost" below.

## Rollback plan

**Bad code, schema unchanged (most deploys).**
On the web service **Deploys** page click **Rollback** on the last good deploy, then do the same on the worker. A Dashboard rollback turns auto deploy off for that service, so a new commit cannot undo it. Fix forward on `main`, then run a manual deploy again after your go-ahead (auto deploy stays off unless you decide to turn it on). Hobby keeps the last 5 builds for rollback.

**Bad deploy with a migration.**
Render rollback reverts code, not the database. Our migrations are additive, so the old code runs on the newer schema; roll back the code as above and leave the schema alone. Do not run `flask db downgrade` on staging or production as a reflex.

Migration downgrade policy:

1. Default is roll forward: write a new migration that fixes the problem.
2. A downgrade is allowed only for an additive migration whose new tables or columns hold nothing you need, only after a backup (below), and only from the web service Shell: `flask --app wsgi db downgrade <previous_revision>`. Then roll the code back.
3. A destructive or data rewriting migration (drop, rename, type change, backfill) is T3 on its own: it needs its own checklist, and a backup is taken right before the deploy that runs it.

**Backups before risky migrations.**
Render Postgres on a paid plan keeps point in time recovery for the last 3 days on Hobby (7 on Pro). Before any T2 or T3 migration reaches `main`:

1. Database **Recovery** page, **Create export** (a logical backup Render keeps for 7 days). Download it for anything you need longer.
2. Or from your machine: `pg_dump --dbname=<EXTERNAL_DATABASE_URL> -n public --no-owner > staging-YYYYMMDD.sql`.
3. To recover: **Restore Database** (point in time) creates a new database; check it, point `DATABASE_URL` at it (edit the env var on both services or the Blueprint `fromDatabase` name), redeploy, then retire the old one.

**Stop everything fast.**
Suspend the web service and the worker from their Settings pages. Suspended services stop billing compute; the database keeps its data (and its bill).

## Env vars and secrets

Set by `render.yaml` (no secrets):

| Name | Where | Value | Why |
|---|---|---|---|
| `APP_ENV` | group | `staging` | Selects `StagingConfig` (requires `SECRET_KEY`, secure cookies) |
| `DISPLAY_TZ` | group | `America/Los_Angeles` | Times on pages and the nightly hour |
| `LOG_JSON`, `LOG_LEVEL` | group | `true`, `INFO` | Structured logs in the Render log viewer |
| `SIGNUP_MODE` | group | `invite` | No open sign up |
| `RUN_MIGRATIONS` | group | `0` | The entrypoint does not migrate; the pre deploy step does |
| `CONNECTOR_ALLOW_NETWORK` | group | `false` | Staging makes no outbound connector, RSS or browser request |
| `WORLDDATA_BROWSER_LIVE_FETCH` | group | `0` | World Data browser feeds read fixtures only |
| `CONNECTOR_RAW_ARCHIVE` | group | `false` | Render disks are wiped on each deploy |
| `REQUIRE_DB_ENGINE` | group | `postgresql` | The pre deploy step refuses SQLite |
| `DATABASE_URL` | both | from `hello-db-staging-db` | Internal connection string; the app converts it to psycopg 3 |
| `PORT` | web | `5055` | Where Render routes traffic (gunicorn binds `0.0.0.0:5055` in the image) |
| `FORWARDED_ALLOW_IPS` | web | `*` | Trust Render's proxy headers so the app sees https |
| `SCHEDULER_ENABLED` | web | `false` | Jobs run only in the worker |
| `SEED_ON_DEPLOY` | web | `1` | Run the idempotent offline seed after each migration (staging demo data) |

Secrets (`sync: false`, typed once in the Dashboard, never in Git):

| Name | Where | Staging | Production later |
|---|---|---|---|
| `SECRET_KEY` | web and worker, same value | Required | Required, a different key from staging |
| `FRED_API_KEY`, `EIA_API_KEY`, `USDA_NASS_API_KEY`, `TIINGO_API_KEY` | worker | Leave blank | Danny's own free keys, when live refresh is approved |
| `BLS_API_KEY` | worker | Leave blank | Optional (BLS works without a key) |

Render ignores `sync: false` entries when it re syncs an existing Blueprint, so a new secret added later must also be typed in the Dashboard by hand.

Deliberately **not** set: `DEV_OWNER_PASSWORD` (no default password owner on a public URL), `ALERT_WEBHOOK_URL` (outbound sends are T3), `ENABLED_APPS` (all apps on), `MAP_STYLE_URL` (Real Estate maps fall back to tables).

## What stays OFF in staging

* **Live World Data browser fetch**: `WORLDDATA_BROWSER_LIVE_FETCH=0`, and even if it were on, `CONNECTOR_ALLOW_NETWORK=false` makes `fetch_browser_body` read fixtures only.
* **Live data refresh**: the seed creates every Commodities catalog schedule **paused**, and `CONNECTOR_ALLOW_NETWORK=false` makes the shared HTTP transport refuse any connector request (FRED, EIA, NASS, Tiingo, BLS, Pink Sheet) and makes RSS feeds read fixtures. Connector keys are blank.
* **Outbound alerts**: no `ALERT_WEBHOOK_URL`; alerts stay in the in app inbox.
* **Open sign up**: `SIGNUP_MODE=invite`.
* **Jobs in the web process**: `SCHEDULER_ENABLED=false` on web; only the worker runs jobs.

Turning any of these on (for example live refresh with real keys) is its own T3 change with a checklist, and belongs to production, not staging.

## Cost

Prices from render.com/pricing, checked Oct 7, 2026 (Hobby workspace $0 per month plus compute):

| Item | Plan | Per month |
|---|---|---|
| Web service | `0.5c-512mb` | $7.00 |
| Background worker | `0.5c-512mb` | $7.00 |
| Postgres compute | `0.1c-256mb` | $6.00 |
| Postgres storage | 5 GB at $0.30 per GB | $1.50 |
| **Staging total** | | **about $21.50** |

Notes:

* Billing is prorated by the second; suspending the two services stops their compute charge.
* Why not Free: a free web service cannot run a `preDeployCommand` (no migrations), background workers have no free plan, and free Postgres expires after 30 days with no backups.
* Storage can grow later but never shrink, which is why the disk starts at 5 GB. Without `diskSizeGB` Render would default this tier to 15 GB ($4.50).
* Hobby includes 5 GB of bandwidth and 500 build pipeline minutes a month. Each commit to `main` builds two Docker images and runs one pre deploy, roughly 5 to 10 minutes, so about 50 to 100 merges a month fit; after that it is $5 per 1,000 minutes.
* A production stack later (same web and worker, `0.5c-1g` Postgres at $19 for 1 GB RAM, 5 GB disk) is about $34.50 more, about $56 for both. That is close to the report's $33 estimate for one stack (it left out storage).
* A custom domain is included (2 per Hobby workspace).

## Decisions for Danny

1. **Plans**: the staging plans above (about $21.50 a month), or a bigger database now.
2. **Region**: `oregon` (closest to Los Angeles). It cannot be changed after creation.
3. **Domain**: the free `onrender.com` URL only, or a custom name such as `staging.<your domain>` (DNS change on your side).
4. **Secrets**: who generates `SECRET_KEY` and where it is kept; confirm connector keys stay blank on staging.
5. **Git source and auto deploy**: which hosted repo and `main` Render builds from. Auto deploy ships `"off"`; turning it on to `commit` means every Origin sync redeploys staging, so that is your call.
6. **Production**: when to add a second stack (copy the three resources with `-prod` names, `APP_ENV=production`, `autoDeployTrigger: "off"` and manual deploys or a tag flow), and whether it gets live refresh.
